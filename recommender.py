"""
recommender.py
==============
ML-powered recommendation engine for VESTURE.

Techniques used:
  1. Content-Based Filtering  — TF-IDF on product name + category + tags + description
  2. Collaborative Filtering  — user-item matrix with cosine similarity (item-item)
  3. Hybrid Scorer            — weighted blend + popularity boost + cold-start fallback
"""

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from collections import defaultdict


#  Content-Based Filtering
class ContentBasedRecommender:
    """
    Builds a TF-IDF matrix from product name + category + tags + description,
    then returns the N most similar products to a given seed product.
    """

    def __init__(self):
        self.vectorizer   = TfidfVectorizer(stop_words="english", ngram_range=(1, 2))
        self.tfidf_matrix = None
        self.product_ids  = []

    def fit(self, products):
        """products: list of dicts with id, name, category, cat_label, tags, description"""
        if not products:
            self.tfidf_matrix = None
            self.product_ids  = []
            return
        self.product_ids = [p["id"] for p in products]
        corpus = [
            "{} {} {} {} {}".format(
                p.get("name", ""),
                p.get("cat_label", ""),
                p.get("category", ""),
                " ".join(p.get("tags", [])),
                p.get("description", ""),
            )
            for p in products
        ]
        self.tfidf_matrix = self.vectorizer.fit_transform(corpus)

    def similar(self, product_id, n=8):
        """Return list of (product_id, score) sorted desc, excluding the seed."""
        if self.tfidf_matrix is None or product_id not in self.product_ids:
            return []
        idx     = self.product_ids.index(product_id)
        sim_row = cosine_similarity(
            self.tfidf_matrix[idx], self.tfidf_matrix
        ).flatten()
        pairs = [
            (self.product_ids[i], float(sim_row[i]))
            for i in range(len(self.product_ids))
            if self.product_ids[i] != product_id
        ]
        return sorted(pairs, key=lambda x: x[1], reverse=True)[:n]


#  Collaborative Filtering
class CollaborativeRecommender:
    """
    Builds a user-item interaction matrix.
    Interaction weights: browse=1, favourite=2, purchase=3.
    Uses item-item cosine similarity to score unseen items for a user.
    """

    def __init__(self):
        self.item_sim_matrix = None
        self.product_ids     = []
        self.user_item_df    = None

    def fit(self, interactions):
        """
        interactions: list of dicts {user_id, product_id, weight}
        """
        if not interactions:
            self.item_sim_matrix = None
            self.user_item_df    = None
            self.product_ids     = []
            return

        df = pd.DataFrame(interactions)
        # Sum weights per (user, product) pair
        df = df.groupby(["user_id", "product_id"], as_index=False)["weight"].sum()
        pivot = df.pivot(
            index="user_id", columns="product_id", values="weight"
        ).fillna(0)

        self.user_item_df = pivot
        self.product_ids  = list(pivot.columns)

        # Item-item cosine similarity: each item is a vector over users
        item_matrix          = pivot.values.T            # (n_products, n_users)
        self.item_sim_matrix = cosine_similarity(item_matrix)

    def recommend_for_user(self, user_id, n=8):
        """
        Returns list of (product_id, score) for items the user hasn't interacted with.
        """
        if self.user_item_df is None:
            return []
        if user_id not in self.user_item_df.index:
            return []

        user_row   = self.user_item_df.loc[user_id].values   # (n_products,)
        interacted = {
            self.product_ids[i]
            for i, v in enumerate(user_row) if v > 0
        }

        # Predicted scores via dot product with item-sim matrix
        scores = user_row @ self.item_sim_matrix              # (n_products,)
        pairs  = [
            (self.product_ids[i], float(scores[i]))
            for i in range(len(self.product_ids))
            if self.product_ids[i] not in interacted and scores[i] > 0
        ]
        return sorted(pairs, key=lambda x: x[1], reverse=True)[:n]


#  Hybrid Engine
class HybridRecommender:
    """
    Combines content-based + collaborative signals into a single ranked list.
    Handles cold-start users via popularity fallback.
    """

    CB_WEIGHT = 0.4
    CF_WEIGHT = 0.6

    def __init__(self):
        self.cb          = ContentBasedRecommender()
        self.cf          = CollaborativeRecommender()
        self._popularity = {}   # product_id → purchase count
        self._all_ids    = []

    # ── Training ──────────────────────────────────────────────
    def fit(self, products, interactions, order_items):
        """
        products     : list of product dicts (from Product.to_dict())
        interactions : list of {user_id, product_id, weight}
        order_items  : list of {product_id, qty}
        """
        self._all_ids = [p["id"] for p in products]

        # Build popularity map
        pop = defaultdict(int)
        for oi in order_items:
            pop[oi["product_id"]] += oi.get("qty", 1)
        self._popularity = dict(pop)

        self.cb.fit(products)
        self.cf.fit(interactions)

    # ── Inference ─────────────────────────────────────────────
    def recommend(self, user_id=None, seed_product_id=None,
                  exclude_ids=None, n=8):
        """
        Returns a list of product_ids (length ≤ n).

        Strategy:
          user_id provided        → CF + optional CB blend
          seed_product_id only    → CB only
          neither                 → popularity-based cold start
        """
        if not self._all_ids:
            return []

        exclude = set(exclude_ids or [])
        scores  = defaultdict(float)

        # ── Collaborative signal
        if user_id is not None:
            cf_pairs = self.cf.recommend_for_user(user_id, n=n * 4)
            for pid, s in cf_pairs:
                scores[pid] += self.CF_WEIGHT * s

        # ── Content-based signal
        if seed_product_id is not None:
            cb_pairs = self.cb.similar(seed_product_id, n=n * 4)
            for pid, s in cb_pairs:
                scores[pid] += self.CB_WEIGHT * s

        # ── Popularity boost (log-scaled, max 10% contribution)
        max_pop = max(self._popularity.values()) if self._popularity else 1
        for pid, cnt in self._popularity.items():
            if pid in self._all_ids:
                boost = 0.1 * (np.log1p(cnt) / np.log1p(max_pop))
                scores[pid] += boost

        # ── Sort by score, apply exclusions
        ranked = [
            pid for pid, _ in
            sorted(scores.items(), key=lambda x: x[1], reverse=True)
            if pid not in exclude and pid in self._all_ids
        ]

        # ── Popularity fallback to fill remaining slots
        if len(ranked) < n:
            pop_sorted = sorted(
                self._all_ids,
                key=lambda pid: self._popularity.get(pid, 0),
                reverse=True,
            )
            for pid in pop_sorted:
                if pid not in exclude and pid not in ranked:
                    ranked.append(pid)
                if len(ranked) >= n:
                    break

        return ranked[:n]


#  DB helpers (called inside Flask app context)
def _build_interactions():
    """Read BrowseHistory, Favorite, OrderItem → unified interaction list."""
    from models import BrowseHistory, Favorite, OrderItem

    interactions = []

    for bh in BrowseHistory.query.all():
        interactions.append({
            "user_id":    bh.user_id,
            "product_id": bh.product_id,
            "weight":     min(bh.views, 5),
        })

    for fav in Favorite.query.all():
        interactions.append({
            "user_id":    fav.user_id,
            "product_id": fav.product_id,
            "weight":     2,
        })

    for oi in OrderItem.query.all():
        interactions.append({
            "user_id":    oi.order.user_id,
            "product_id": oi.product_id,
            "weight":     3,
        })

    return interactions


def _build_order_items():
    from models import OrderItem
    return [{"product_id": oi.product_id, "qty": oi.qty}
            for oi in OrderItem.query.all()]


#  Module-level singleton + public API
_engine    = HybridRecommender()
_fitted    = False   # has been fitted at least once


def fit_engine():
    """
    (Re-)fit the engine from the current DB state.
    Call this:
      - once at app startup (inside app context)
      - after any write that changes interactions (order, fav, browse)
      - after any product add/edit/delete
    """
    global _fitted
    try:
        from models import Product
        products     = [p.to_dict() for p in Product.query.all()]
        interactions = _build_interactions()
        order_items  = _build_order_items()
        _engine.fit(products, interactions, order_items)
        _fitted = True
    except Exception as e:
        # Don't crash the app if recommender fails
        print(f"[recommender] fit_engine error: {e}")


def get_recommendations(user_id=None, seed_product_id=None,
                        exclude_ids=None, n=8):
    """Public API — returns a list of product IDs."""
    if not _fitted:
        return []
    return _engine.recommend(
        user_id=user_id,
        seed_product_id=seed_product_id,
        exclude_ids=exclude_ids,
        n=n,
    )
