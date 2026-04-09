# VESTURE — Smart E-Commerce Recommendation System
## ML-powered clothing brand platform built with Flask + scikit-learn

---

## 🚀 Quick Start

```bash
# 1. Create virtual environment
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run the application
python app.py
```

Open http://127.0.0.1:5000

---

## 🔑 Default Accounts

| Role  | Email                | Password  |
|-------|----------------------|-----------|
| Admin | admin@vesture.com    | admin123  |
| Demo  | demo@vesture.com     | demo123   |

---

## 📁 Project Structure

```
ecommerce-recommendation-system/
├── app.py              ← Flask app factory, all routes
├── database.py         ← SQLAlchemy db instance
├── models.py           ← DB models (User, Product, Order, etc.)
├── recommender.py      ← ML engine (TF-IDF + Collaborative Filtering)
├── requirements.txt    ← Python dependencies
├── static/
│   ├── css/style.css   ← Full luxury dark theme
│   └── js/main.js      ← Frontend interactions
├── templates/
│   ├── base.html           ← Shared layout + navbar + footer
│   ├── index.html          ← Homepage with "Only For You" section
│   ├── shop.html           ← Product listing + filters
│   ├── product.html        ← Product detail + similar items
│   ├── cart.html           ← Shopping cart
│   ├── checkout.html       ← Checkout + shipping form
│   ├── orders.html         ← Client order history
│   ├── favorites.html      ← Client favourites
│   ├── login.html          ← Sign in
│   ├── register.html       ← Register
│   └── admin/
│       ├── base_admin.html ← Admin layout + sidebar
│       ├── dashboard.html  ← Stats, recent orders, low stock
│       ├── products.html   ← Add/edit/delete products + stock
│       ├── product_edit.html ← Edit product form
│       └── orders.html     ← Order management + status update
└── instance/
    └── ecommerce.db    ← SQLite database (auto-created on first run)
```

---

## 🧠 ML Recommendation Engine

**File:** `recommender.py`

### Techniques Used
1. **Content-Based Filtering** — TF-IDF vectorisation of product name, category, tags, and description. Finds similar items using cosine similarity.
2. **Collaborative Filtering** — User–item interaction matrix. Interaction weights: browse=1, favourite=2, purchase=3. Item–item cosine similarity used for personalised scoring.
3. **Hybrid Scorer** — Weighted blend (CF 60% + CB 40%) with a logarithmic popularity boost.
4. **Cold-Start Fallback** — New users see popularity-based recommendations.

### When the Engine Re-fits
- On every product page view (browse tracking)
- On every favourite toggle
- On every order placement
- On every admin product add/edit/delete

---

## 🛠 Features

### Customer Side
- 🏠 Homepage with hero, category grid, "Only For You" ML section, New Arrivals
- 🛍 Shop page with category + type (formal/casual) + sort filters
- 📄 Product detail with size selector, stock per size, similar items
- 🛒 Session-based cart with qty update and remove
- ✅ Checkout with shipping form + payment method selection
- 📦 Order history with status badges
- ❤️ Favourites with AJAX toggle
- 🔐 Auth (register / login / logout) with Flask-Login + bcrypt

### Admin Side (login: admin@vesture.com / admin123)
- 📊 Dashboard with stats, recent orders, low stock alerts
- 👕 Products: full table, add product, edit product, delete product
- 📦 Orders: list all orders, update status (Processing → Shipped → Delivered)
- 📉 Stock: visible in product table per size with colour-coded indicators

### Clothing Categories
Shirt (Formal & Casual), Pant (Formal & Casual), Jacket (Formal & Casual),
Shoes (Formal & Casual), T-Shirt — **20 default products** pre-seeded.

---

## 🗄 Database Models

| Model         | Purpose                              |
|---------------|--------------------------------------|
| User          | Authentication, role (admin/client)  |
| Category      | Clothing categories with icons       |
| Product       | Items with price, badge, tags        |
| Stock         | Per-product per-size inventory       |
| Order         | Customer orders with address/payment |
| OrderItem     | Line items within an order           |
| Favorite      | User saved items                     |
| BrowseHistory | Click/view tracking for ML           |

---

## 🔧 Technologies

- **Backend:** Python 3.10+, Flask 3, Flask-Login, Flask-Bcrypt
- **Database:** SQLAlchemy + SQLite (swap to PostgreSQL for production)
- **ML:** scikit-learn (TF-IDF, cosine similarity), pandas, numpy
- **Frontend:** Jinja2, vanilla JS, Google Fonts (Cormorant Garamond + DM Sans)
