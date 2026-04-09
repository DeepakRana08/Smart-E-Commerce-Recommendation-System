"""

Admin login: admin@vesture.com / admin123
"""

import json
from datetime import datetime
from flask import (Flask, render_template, redirect, url_for, request,
                   session, flash, jsonify, abort)
from flask_login import (LoginManager, login_user, logout_user,
                         login_required, current_user)
from flask_bcrypt import Bcrypt
from database import db
from models import (User, Category, Product, Stock,
                    Order, OrderItem, Favorite, BrowseHistory)
import recommender


def create_app():
    app = Flask(__name__)
    app.config["SECRET_KEY"]         = "vesture-secret-key-change-in-prod"
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///ecommerce.db"
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

    db.init_app(app)
    bcrypt = Bcrypt(app)

    login_manager = LoginManager(app)
    login_manager.login_view = "login"
    login_manager.login_message_category = "info"

    @login_manager.user_loader
    def load_user(user_id):
        return User.query.get(int(user_id))

    # ── DB init + seed ────────────────────────────────────────
    with app.app_context():
        db.create_all()
        seed_data(bcrypt)
        recommender.fit_engine()


    @app.context_processor
    def inject_cart():
        cart = session.get("cart", [])
        cart_count = sum(i["qty"] for i in cart)
        return dict(cart_count=cart_count, now=datetime.utcnow())


    @app.route("/")
    def index():
        categories = Category.query.all()
        new_arrivals = (Product.query
                        .filter_by(badge="new")
                        .order_by(Product.created_at.desc())
                        .limit(8).all())

        # Personalised "Only For You"
        for_you = []
        interests = []
        if current_user.is_authenticated:
            rec_ids = recommender.get_recommendations(
                user_id=current_user.id, n=8
            )
            if rec_ids:
                for_you = Product.query.filter(Product.id.in_(rec_ids)).all()
                # Preserve ML ranking order
                id_order = {pid: i for i, pid in enumerate(rec_ids)}
                for_you.sort(key=lambda p: id_order.get(p.id, 99))
            else:
                # New user with no history: show newest products
                for_you = Product.query.order_by(Product.created_at.desc()).limit(8).all()

            # Derive interest labels for banner
            from collections import Counter
            hist = (BrowseHistory.query
                    .filter_by(user_id=current_user.id)
                    .order_by(BrowseHistory.views.desc())
                    .limit(10).all())
            cats = Counter(bh.product.category.label for bh in hist if bh.product)
            interests = [c for c, _ in cats.most_common(3)]
        else:
            # Logged-out: show new arrivals as default
            for_you = (Product.query
                       .order_by(Product.created_at.desc())
                       .limit(8).all())

        # Ensure for_you is never empty
        if not for_you:
            for_you = Product.query.order_by(Product.created_at.desc()).limit(8).all()

        return render_template("index.html",
                               categories=categories,
                               new_arrivals=new_arrivals,
                               for_you=for_you,
                               interests=interests)

    # ── Shop (all products + filter)
    @app.route("/shop")
    def shop():
        cat_filter  = request.args.get("cat", "all")
        type_filter = request.args.get("type", "all")   # formal | casual | all
        sort        = request.args.get("sort", "new")

        q = Product.query.join(Category)
        if cat_filter != "all":
            q = q.filter(Category.key.contains(cat_filter))
        if type_filter in ("formal", "casual"):
            q = q.filter(Category.key.contains(type_filter))
        if sort == "price_asc":
            q = q.order_by(Product.price.asc())
        elif sort == "price_desc":
            q = q.order_by(Product.price.desc())
        else:
            q = q.order_by(Product.created_at.desc())

        products   = q.all()
        categories = Category.query.all()
        return render_template("shop.html",
                               products=products,
                               categories=categories,
                               cat_filter=cat_filter,
                               type_filter=type_filter,
                               sort=sort)

    
    @app.route("/for-you")
    def for_you_page():
        from collections import Counter

        if not current_user.is_authenticated:
            # Guest: show trending / newest with a prompt to sign in
            trending = (Product.query
                        .order_by(Product.created_at.desc())
                        .limit(16).all())
            return render_template("for_you.html",
                                   products=trending,
                                   interests=[],
                                   history_count=0,
                                   fav_count=0,
                                   order_count=0,
                                   is_personalised=False)

        # Always refit so recommendations reflect latest activity
        recommender.fit_engine()

        # Gather user signals
        history = (BrowseHistory.query
                   .filter_by(user_id=current_user.id)
                   .order_by(BrowseHistory.views.desc())
                   .all())
        fav_count   = Favorite.query.filter_by(user_id=current_user.id).count()
        order_count = (Order.query
                       .filter_by(user_id=current_user.id)
                       .count())

        # Interest labels from browse history
        cats      = Counter(bh.product.category.label for bh in history if bh.product)
        interests = [c for c, _ in cats.most_common(5)]

        # Seed product = most-viewed product
        seed_id = history[0].product_id if history else None

        # Get hybrid recommendations
        rec_ids = recommender.get_recommendations(
            user_id=current_user.id,
            seed_product_id=seed_id,
            n=16,
        )

        if rec_ids:
            products  = Product.query.filter(Product.id.in_(rec_ids)).all()
            id_order  = {pid: i for i, pid in enumerate(rec_ids)}
            products.sort(key=lambda p: id_order.get(p.id, 99))
            is_personalised = True
        else:
            # Cold-start: newest products
            products        = Product.query.order_by(Product.created_at.desc()).limit(16).all()
            is_personalised = False

        return render_template("for_you.html",
                               products=products,
                               interests=interests,
                               history_count=len(history),
                               fav_count=fav_count,
                               order_count=order_count,
                               is_personalised=is_personalised)

    # ── Product detail ────────────────────────────────────────
    @app.route("/product/<int:pid>")
    def product(pid):
        p = Product.query.get_or_404(pid)

        # Track browse history
        if current_user.is_authenticated:
            bh = BrowseHistory.query.filter_by(
                user_id=current_user.id, product_id=pid).first()
            if bh:
                bh.views    += 1
                bh.last_seen = datetime.utcnow()
            else:
                bh = BrowseHistory(user_id=current_user.id,
                                   product_id=pid, views=1)
                db.session.add(bh)
            db.session.commit()
            # Refit recommender so next "For You" reflects latest browsing
            recommender.fit_engine()

        # Content-based similar items
        similar_ids = recommender.get_recommendations(
            seed_product_id=pid,
            exclude_ids=[pid],
            n=4,
        )
        similar = Product.query.filter(Product.id.in_(similar_ids)).all()

        is_fav = False
        if current_user.is_authenticated:
            is_fav = Favorite.query.filter_by(
                user_id=current_user.id, product_id=pid).first() is not None

        sizes = ["XS", "S", "M", "L", "XL"]
        return render_template("product.html",
                               product=p,
                               similar=similar,
                               is_fav=is_fav,
                               sizes=sizes)

   
    #  CART (session-based)
    @app.route("/cart")
    def cart():
        cart_items = []
        subtotal   = 0
        for item in session.get("cart", []):
            p = Product.query.get(item["product_id"])
            if p:
                line_total = p.price * item["qty"]
                subtotal  += line_total
                cart_items.append({
                    "product":    p,
                    "size":       item["size"],
                    "qty":        item["qty"],
                    "line_total": line_total,
                })
        return render_template("cart.html",
                               cart_items=cart_items,
                               subtotal=subtotal)

    @app.route("/cart/add", methods=["POST"])
    def cart_add():
        pid  = int(request.form["product_id"])
        size = request.form["size"]
        qty  = int(request.form.get("qty", 1))

        p = Product.query.get_or_404(pid)
        if p.stock_for(size) < qty:
            flash(f"Sorry, only {p.stock_for(size)} in size {size} left.", "danger")
            return redirect(url_for("product", pid=pid))

        cart = session.get("cart", [])
        for item in cart:
            if item["product_id"] == pid and item["size"] == size:
                item["qty"] = min(item["qty"] + qty, p.stock_for(size))
                break
        else:
            cart.append({"product_id": pid, "size": size, "qty": qty})
        session["cart"]     = cart
        session.modified    = True
        flash(f"'{p.name}' ({size}) added to cart!", "success")
        return redirect(request.referrer or url_for("cart"))

    @app.route("/cart/remove", methods=["POST"])
    def cart_remove():
        pid  = int(request.form["product_id"])
        size = request.form["size"]
        cart = [i for i in session.get("cart", [])
                if not (i["product_id"] == pid and i["size"] == size)]
        session["cart"]  = cart
        session.modified = True
        return redirect(url_for("cart"))

    @app.route("/cart/update", methods=["POST"])
    def cart_update():
        pid  = int(request.form["product_id"])
        size = request.form["size"]
        qty  = int(request.form["qty"])
        cart = session.get("cart", [])
        for item in cart:
            if item["product_id"] == pid and item["size"] == size:
                item["qty"] = max(1, qty)
                break
        session["cart"]  = cart
        session.modified = True
        return redirect(url_for("cart"))

    #  CHECKOUT  &  ORDERS

    @app.route("/checkout", methods=["GET", "POST"])
    @login_required
    def checkout():
        cart = session.get("cart", [])
        if not cart:
            flash("Your cart is empty.", "info")
            return redirect(url_for("cart"))

        cart_items = []
        subtotal   = 0
        for item in cart:
            p = Product.query.get(item["product_id"])
            if p:
                line_total = p.price * item["qty"]
                subtotal  += line_total
                cart_items.append({"product": p, "size": item["size"],
                                   "qty": item["qty"], "line_total": line_total})

        if request.method == "POST":
            # Validate stock
            for item in cart:
                p  = Product.query.get(item["product_id"])
                st = Stock.query.filter_by(
                    product_id=item["product_id"], size=item["size"]).first()
                if not st or st.qty < item["qty"]:
                    flash(f"'{p.name}' ({item['size']}) is out of stock.", "danger")
                    return redirect(url_for("cart"))

            # Create order
            order = Order(
                user_id        = current_user.id,
                customer_name  = request.form["name"],
                address        = request.form["address"],
                city           = request.form.get("city", ""),
                pincode        = request.form.get("pincode", ""),
                phone          = request.form.get("phone", ""),
                payment_method = request.form.get("payment", "cod"),
                total          = subtotal,
                status         = "processing",
            )
            db.session.add(order)
            db.session.flush()   # get order.id

            # Create items & decrement stock
            for item in cart:
                p  = Product.query.get(item["product_id"])
                st = Stock.query.filter_by(
                    product_id=item["product_id"], size=item["size"]).first()
                st.qty -= item["qty"]
                oi = OrderItem(order_id=order.id, product_id=p.id,
                               size=item["size"], qty=item["qty"], price=p.price)
                db.session.add(oi)

            db.session.commit()
            session["cart"]  = []
            session.modified = True
            recommender.fit_engine()
            flash(f"Order #{order.id} placed successfully! 🎉", "success")
            return redirect(url_for("orders"))

        return render_template("checkout.html",
                               cart_items=cart_items,
                               subtotal=subtotal,
                               user=current_user)

    @app.route("/orders")
    @login_required
    def orders():
        user_orders = (Order.query
                       .filter_by(user_id=current_user.id)
                       .order_by(Order.created_at.desc())
                       .all())
        return render_template("orders.html", orders=user_orders)

    #  FAVORITES

    @app.route("/favorites")
    @login_required
    def favorites():
        favs = (Favorite.query
                .filter_by(user_id=current_user.id)
                .order_by(Favorite.created_at.desc())
                .all())
        return render_template("favorites.html", favorites=favs)

    @app.route("/favorites/toggle/<int:pid>", methods=["POST"])
    @login_required
    def fav_toggle(pid):
        Product.query.get_or_404(pid)
        fav = Favorite.query.filter_by(
            user_id=current_user.id, product_id=pid).first()
        if fav:
            db.session.delete(fav)
            msg = "Removed from favorites."
        else:
            db.session.add(Favorite(user_id=current_user.id, product_id=pid))
            msg = "Added to favorites ❤️"
        db.session.commit()
        recommender.fit_engine()
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({"favorited": fav is None, "message": msg})
        flash(msg, "success")
        return redirect(request.referrer or url_for("favorites"))

    #  AUTH

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("index"))
        if request.method == "POST":
            user = User.query.filter_by(email=request.form["email"]).first()
            if user and bcrypt.check_password_hash(user.password, request.form["password"]):
                login_user(user, remember=True)
                flash(f"Welcome back, {user.name}! 👋", "success")
                nxt = request.args.get("next")
                return redirect(nxt or url_for("index"))
            flash("Invalid email or password.", "danger")
        return render_template("login.html")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if current_user.is_authenticated:
            return redirect(url_for("index"))
        if request.method == "POST":
            if User.query.filter_by(email=request.form["email"]).first():
                flash("Email already registered.", "danger")
                return render_template("register.html")
            user = User(
                name     = request.form["name"],
                email    = request.form["email"],
                password = bcrypt.generate_password_hash(
                    request.form["password"]).decode("utf-8"),
            )
            db.session.add(user)
            db.session.commit()
            login_user(user, remember=True)
            flash(f"Welcome to VESTURE, {user.name}! 🎉", "success")
            return redirect(url_for("index"))
        return render_template("register.html")

    @app.route("/logout")
    @login_required
    def logout():
        logout_user()
        flash("You have been signed out.", "info")
        return redirect(url_for("index"))

    #  ADMIN ROUTES  (admin_required decorator)

    def admin_required(f):
        from functools import wraps
        @wraps(f)
        def decorated(*args, **kwargs):
            if not current_user.is_authenticated or not current_user.is_admin:
                abort(403)
            return f(*args, **kwargs)
        return login_required(decorated)

    @app.route("/admin")
    @admin_required
    def admin_dashboard():
        total_products = Product.query.count()
        total_orders   = Order.query.count()
        total_users    = User.query.filter_by(is_admin=False).count()
        total_revenue  = db.session.query(
            db.func.sum(Order.total)).scalar() or 0
        total_stock    = db.session.query(
            db.func.sum(Stock.qty)).scalar() or 0
        recent_orders  = (Order.query
                          .order_by(Order.created_at.desc())
                          .limit(10).all())
        low_stock = (Stock.query
                     .filter(Stock.qty < 5)
                     .order_by(Stock.qty.asc())
                     .limit(10).all())
        return render_template("admin/dashboard.html",
                               total_products=total_products,
                               total_orders=total_orders,
                               total_users=total_users,
                               total_revenue=total_revenue,
                               total_stock=total_stock,
                               recent_orders=recent_orders,
                               low_stock=low_stock)

    @app.route("/admin/products")
    @admin_required
    def admin_products():
        products   = Product.query.order_by(Product.created_at.desc()).all()
        categories = Category.query.all()
        return render_template("admin/products.html",
                               products=products,
                               categories=categories)

    @app.route("/admin/products/add", methods=["POST"])
    @admin_required
    def admin_product_add():
        cat_id = int(request.form["category_id"])
        p = Product(
            name        = request.form["name"],
            description = request.form.get("description", ""),
            price       = float(request.form["price"]),
            orig_price  = float(request.form["orig_price"]) if request.form.get("orig_price") else None,
            badge       = request.form.get("badge", ""),
            tags        = request.form.get("tags", ""),
            image_url   = request.form.get("image_url", ""),
            category_id = cat_id,
        )
        db.session.add(p)
        db.session.flush()
        for size in ["XS", "S", "M", "L", "XL"]:
            qty = int(request.form.get(f"stock_{size}", 0))
            db.session.add(Stock(product_id=p.id, size=size, qty=qty))
        db.session.commit()
        recommender.fit_engine()
        flash("Product added successfully.", "success")
        return redirect(url_for("admin_products"))

    @app.route("/admin/products/edit/<int:pid>", methods=["GET", "POST"])
    @admin_required
    def admin_product_edit(pid):
        p          = Product.query.get_or_404(pid)
        categories = Category.query.all()
        if request.method == "POST":
            p.name        = request.form["name"]
            p.description = request.form.get("description", "")
            p.price       = float(request.form["price"])
            p.orig_price  = float(request.form["orig_price"]) if request.form.get("orig_price") else None
            p.badge       = request.form.get("badge", "")
            p.tags        = request.form.get("tags", "")
            p.image_url   = request.form.get("image_url", p.image_url)
            p.category_id = int(request.form["category_id"])
            for size in ["XS", "S", "M", "L", "XL"]:
                st = Stock.query.filter_by(product_id=p.id, size=size).first()
                qty = int(request.form.get(f"stock_{size}", 0))
                if st:
                    st.qty = qty
                else:
                    db.session.add(Stock(product_id=p.id, size=size, qty=qty))
            db.session.commit()
            recommender.fit_engine()
            flash("Product updated.", "success")
            return redirect(url_for("admin_products"))
        return render_template("admin/product_edit.html",
                               product=p,
                               categories=categories,
                               sizes=["XS", "S", "M", "L", "XL"])

    @app.route("/admin/products/delete/<int:pid>", methods=["POST"])
    @admin_required
    def admin_product_delete(pid):
        p = Product.query.get_or_404(pid)
        db.session.delete(p)
        db.session.commit()
        recommender.fit_engine()
        flash("Product deleted.", "success")
        return redirect(url_for("admin_products"))

    @app.route("/admin/orders")
    @admin_required
    def admin_orders():
        all_orders = (Order.query
                      .order_by(Order.created_at.desc())
                      .all())
        return render_template("admin/orders.html", orders=all_orders)

    @app.route("/admin/orders/status/<int:oid>", methods=["POST"])
    @admin_required
    def admin_order_status(oid):
        o        = Order.query.get_or_404(oid)
        o.status = request.form["status"]
        db.session.commit()
        flash(f"Order #{oid} marked as {o.status}.", "success")
        return redirect(url_for("admin_orders"))

    @app.route("/admin/stock/update", methods=["POST"])
    @admin_required
    def admin_stock_update():
        data = request.get_json()
        st   = Stock.query.filter_by(
            product_id=data["product_id"], size=data["size"]).first()
        if st:
            st.qty = max(0, int(data["qty"]))
            db.session.commit()
            return jsonify({"ok": True})
        return jsonify({"ok": False}), 404

    # ── 403 / 404 handlers ───────────────────────────────────
    @app.errorhandler(403)
    def forbidden(e):
        return render_template("403.html"), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template("404.html"), 404

    return app


#  Seed data
def seed_data(bcrypt):
    from models import Category, Product, Stock, User

    if Category.query.count():
        return   # already seeded

    # ── Categories ──────────────────────────────────────────
    # icon = path relative to static/ (used with url_for('static', filename=...))
    cats_raw = [
        ("shirt-formal",  "Formal Shirt",  "images/products/shirts/formal/33c226f4131b52f1837b01487c057ed2.jpg"),
        ("shirt-casual",  "Casual Shirt",  "images/products/shirts/casual/1b26aa775d848d9429fddd497c11d010.jpg"),
        ("pant-formal",   "Formal Pant",   "images/products/pants/formal/4821a817ac0ce01a25d347c12452f831.jpg"),
        ("pant-casual",   "Casual Pant",   "images/products/pants/casual/5ccfbfce0275839cb52565ab0f4e90c4.jpg"),
        ("jacket-formal", "Formal Jacket", "images/products/jackets/formal/69dde56c8b5944aa39d9869f47ab3012.jpg"),
        ("jacket-casual", "Casual Jacket", "images/products/jackets/casual/4ee0a2d47e8d1965a14c7f1d9845b15e.jpg"),
        ("shoes-formal",  "Formal Shoes",  "images/products/shoes/formal/35f73a74365eefeaec6165e2054500ef.jpg"),
        ("shoes-casual",  "Casual Shoes",  "images/products/shoes/casual/3ce70bfdde9b46150f02d8128b52790a.jpg"),
        ("tshirt",        "T-Shirt",       "images/products/tshirts/13b33d6e2395d5e4feeaf7492888a401.jpg"),
    ]
    cats = {}
    for key, label, icon in cats_raw:
        c = Category(key=key, label=label, icon=icon)
        db.session.add(c)
        db.session.flush()
        cats[key] = c.id

    # ── Products ─────────────────────────────────────────────
    # Each product gets its own unique image from the available files
    products_raw = [
        # (name, cat_key, price, orig, badge, tags, desc, image_path, stock)
        ("Oxford Button-Down Shirt",  "shirt-formal",  1499, 1999, "new",  "slim fit,cotton,oxford weave",
         "Crisp cotton oxford shirt with fine buttondown collar. Perfect for boardroom meetings.",
         "images/products/shirts/formal/144bdcec1b3369c2f1f3ca7572a8ae46.jpg",
         {"XS":5,"S":12,"M":18,"L":10,"XL":6}),

        ("Herringbone Dress Shirt",   "shirt-formal",  1799, None, "",     "regular fit,herringbone,premium",
         "Classic herringbone pattern shirt for a distinguished appearance.",
         "images/products/shirts/formal/33c226f4131b52f1837b01487c057ed2.jpg",
         {"XS":3,"S":8,"M":15,"L":12,"XL":5}),

        ("Slim Fit Formal Shirt",     "shirt-formal",  1599, 1999, "",     "slim fit,formal,office",
         "Tailored slim-fit formal shirt ideal for professional settings.",
         "images/products/shirts/formal/bfb4d6d036f52e0a8e0ffc397cd19936.jpg",
         {"XS":4,"S":9,"M":14,"L":8,"XL":4}),

        ("Classic White Formal Shirt","shirt-formal",  1299, None, "new",  "classic,white,formal",
         "Timeless white formal shirt for every occasion.",
         "images/products/shirts/formal/ee7c769c8bd8a3904d051ff5dcaabdb2.jpg",
         {"XS":6,"S":11,"M":16,"L":9,"XL":5}),

        ("Linen Breeze Shirt",        "shirt-casual",   999, 1399, "sale", "relaxed fit,linen,summer",
         "Breathable linen shirt for a relaxed yet stylish look.",
         "images/products/shirts/casual/1b26aa775d848d9429fddd497c11d010.jpg",
         {"XS":8,"S":15,"M":20,"L":8,"XL":4}),

        ("Indigo Chambray Shirt",     "shirt-casual",  1199, None, "new",  "regular fit,chambray,casual",
         "Soft chambray in a rich indigo dye — the weekend essential.",
         "images/products/shirts/casual/35685043ea3ec109b55f490f989621fa.jpg",
         {"XS":6,"S":10,"M":12,"L":9,"XL":3}),

        ("Oxford Casual Shirt",       "shirt-casual",  1099, 1399, "",     "relaxed fit,oxford,weekend",
         "Casual oxford shirt perfect for weekend outings.",
         "images/products/shirts/casual/8d64ef9c67d6c6006e9b48df0355d0f2.jpg",
         {"XS":5,"S":8,"M":13,"L":7,"XL":3}),

        ("Printed Batik Shirt",       "shirt-casual",  1099, None, "new",  "relaxed fit,batik,rayon",
         "Hand-printed batik patterns on soft rayon.",
         "images/products/shirts/casual/d8506ea4d7ad5e99b6ed3887f79928ee.jpg",
         {"XS":5,"S":8,"M":11,"L":7,"XL":3}),

        ("Charcoal Slim Trouser",     "pant-formal",   2199, 2799, "",     "slim fit,wool blend,formal",
         "Tailored charcoal wool-blend trousers with a sharp crease.",
         "images/products/pants/formal/4821a817ac0ce01a25d347c12452f831.jpg",
         {"XS":2,"S":7,"M":14,"L":11,"XL":6}),

        ("Navy Wool Trouser",         "pant-formal",   2499, None, "new",  "regular fit,pure wool,classic",
         "Classic navy trousers cut from pure wool for supreme elegance.",
         "images/products/pants/formal/a9874fe3b7a212c38140ad0221c3198b.jpg",
         {"XS":3,"S":9,"M":16,"L":10,"XL":4}),

        ("Grey Formal Trousers",      "pant-formal",   2299, 2799, "sale", "slim fit,grey,office wear",
         "Sharp grey trousers for a polished office look.",
         "images/products/pants/formal/b90f482c1795d1bcfe3cf690343e35c7.jpg",
         {"XS":3,"S":7,"M":12,"L":9,"XL":4}),

        ("Black Formal Trousers",     "pant-formal",   2199, None, "",     "regular fit,black,formal",
         "Classic black formal trousers for every occasion.",
         "images/products/pants/formal/ec6dbcf7197e1e0475b7a717c5020335.jpg",
         {"XS":2,"S":6,"M":11,"L":8,"XL":4}),

        ("Chino Jogger Pant",         "pant-casual",   1299, 1699, "sale", "slim fit,chino,jogger",
         "Relaxed chino jogger with elasticated waist. Style meets comfort.",
         "images/products/pants/casual/471990969784c730c119f1082a1abb74.jpg",
         {"XS":6,"S":14,"M":20,"L":12,"XL":7}),

        ("Cargo Utility Pant",        "pant-casual",   1599, None, "",     "regular fit,cargo,utility",
         "Multi-pocket cargo pant in washed cotton canvas.",
         "images/products/pants/casual/5ccfbfce0275839cb52565ab0f4e90c4.jpg",
         {"XS":4,"S":10,"M":15,"L":9,"XL":5}),

        ("Slim Casual Chinos",        "pant-casual",   1399, 1799, "new",  "slim fit,chino,casual",
         "Clean slim-cut chinos in earthy tones for weekend wear.",
         "images/products/pants/casual/6389fafd82df73cc36547008d40fc73d.jpg",
         {"XS":5,"S":11,"M":16,"L":10,"XL":4}),

        ("Jogger Track Pants",        "pant-casual",    999, 1299, "sale", "relaxed fit,jogger,cotton",
         "Comfortable cotton jogger pants for casual days.",
         "images/products/pants/casual/958e159cdcd9c9cf99dfe9d7de91fe5e.jpg",
         {"XS":7,"S":14,"M":18,"L":11,"XL":6}),

        ("Black Blazer",              "jacket-formal", 4999, 6999, "sale", "slim fit,blazer,structured",
         "Sharp single-button black blazer in structured wool blend.",
         "images/products/jackets/formal/3540c5bfc1d841c754db3c8cacc3430f.jpg",
         {"XS":2,"S":5,"M":8,"L":6,"XL":3}),

        ("Camel Overcoat",            "jacket-formal", 6499, None, "new",  "regular fit,overcoat,premium",
         "Luxurious camel overcoat for a commanding winter silhouette.",
         "images/products/jackets/formal/69dde56c8b5944aa39d9869f47ab3012.jpg",
         {"XS":1,"S":4,"M":7,"L":5,"XL":2}),

        ("Navy Formal Blazer",        "jacket-formal", 5499, 6999, "",     "regular fit,navy,blazer",
         "Classic navy blazer for formal occasions.",
         "images/products/jackets/formal/a7b8b4469a1f97f75ad2f2068af2df57.jpg",
         {"XS":2,"S":5,"M":9,"L":6,"XL":3}),

        ("Charcoal Suit Jacket",      "jacket-formal", 5999, None, "new",  "slim fit,charcoal,suit",
         "Tailored charcoal suit jacket for a commanding presence.",
         "images/products/jackets/formal/cf5a184c9ca192ec150c4c5255727fc3.jpg",
         {"XS":1,"S":4,"M":7,"L":5,"XL":2}),

        ("Waxed Trucker Jacket",      "jacket-casual", 3299, 3999, "",     "regular fit,waxed cotton,casual",
         "Rugged waxed cotton trucker jacket with contrast stitching.",
         "images/products/jackets/casual/021510aba146f85435010daa46a6712f.jpg",
         {"XS":3,"S":8,"M":12,"L":8,"XL":4}),

        ("Sherpa Fleece Jacket",      "jacket-casual", 2799, None, "new",  "relaxed fit,sherpa,fleece",
         "Ultra-soft sherpa fleece for cozy weekend adventures.",
         "images/products/jackets/casual/363aa08481e055ac445e4f6f150d83f9.jpg",
         {"XS":4,"S":10,"M":14,"L":9,"XL":5}),

        ("Denim Jacket",              "jacket-casual", 2599, 3199, "sale", "regular fit,denim,classic",
         "Classic denim jacket — a timeless casual essential.",
         "images/products/jackets/casual/4ee0a2d47e8d1965a14c7f1d9845b15e.jpg",
         {"XS":5,"S":10,"M":14,"L":9,"XL":4}),

        ("Bomber Jacket",             "jacket-casual", 3099, None, "",     "slim fit,bomber,streetwear",
         "Sleek bomber jacket for an effortlessly cool urban look.",
         "images/products/jackets/casual/c7570a13a30433e862c021b1746716e6.jpg",
         {"XS":3,"S":8,"M":11,"L":7,"XL":3}),

        ("Oxford Brogue Shoes",       "shoes-formal",  3999, 5499, "sale", "leather,brogue,handcrafted",
         "Handcrafted full-brogue oxfords in rich mahogany leather.",
         "images/products/shoes/formal/35f73a74365eefeaec6165e2054500ef.jpg",
         {"XS":0,"S":6,"M":10,"L":8,"XL":4}),

        ("Derby Leather Shoes",       "shoes-formal",  3499, None, "",     "leather,derby,classic",
         "Classic derby shoes in smooth black calfskin.",
         "images/products/shoes/formal/8ac126a0238a8812b8738d71b8f67aa9.jpg",
         {"XS":0,"S":5,"M":9,"L":7,"XL":3}),

        ("Premium Monk Strap Shoes",  "shoes-formal",  4299, 5499, "new",  "leather,monk strap,premium",
         "Refined monk strap shoes in full-grain leather.",
         "images/products/shoes/formal/9443550383a5b15638636c5003ad4956.jpg",
         {"XS":0,"S":4,"M":8,"L":6,"XL":3}),

        ("Classic Loafers",           "shoes-formal",  3199, None, "",     "leather,loafer,slip-on",
         "Slip-on leather loafers for effortless smart-casual dressing.",
         "images/products/shoes/formal/d8d29a4778081a282275c776f2ee0177.jpg",
         {"XS":0,"S":5,"M":9,"L":7,"XL":3}),

        ("White Leather Sneakers",    "shoes-casual",  2299, 2999, "new",  "leather,minimal,sneaker",
         "Clean minimal white sneakers with premium leather upper.",
         "images/products/shoes/casual/3ce70bfdde9b46150f02d8128b52790a.jpg",
         {"XS":0,"S":10,"M":16,"L":12,"XL":6}),

        ("Canvas Slip-On Shoes",      "shoes-casual",  1499, 1999, "sale", "canvas,slip-on,casual",
         "Lightweight canvas slip-ons for everyday casual wear.",
         "images/products/shoes/casual/6aa48f527476d5575a5899b28e1c57e3.jpg",
         {"XS":0,"S":12,"M":18,"L":10,"XL":5}),

        ("Suede Desert Boots",        "shoes-casual",  2699, None, "",     "suede,desert boot,casual",
         "Tan suede desert boots for effortless casual style.",
         "images/products/shoes/casual/9fff4d26b80efc50327325761b3e853c.jpg",
         {"XS":0,"S":7,"M":11,"L":9,"XL":4}),

        ("High-Top Sneakers",         "shoes-casual",  1999, 2599, "new",  "canvas,high-top,streetwear",
         "Bold high-top sneakers for street-ready style.",
         "images/products/shoes/casual/d470826699a2f6b03878f46a1ee63667.jpg",
         {"XS":0,"S":9,"M":14,"L":10,"XL":5}),

        ("Pima Cotton Classic Tee",   "tshirt",         699,  999, "sale", "pima cotton,slim fit,essential",
         "Buttery-soft pima cotton t-shirt in our signature fit.",
         "images/products/tshirts/13b33d6e2395d5e4feeaf7492888a401.jpg",
         {"XS":10,"S":20,"M":25,"L":18,"XL":10}),

        ("Graphic Art Oversized Tee", "tshirt",         899, None, "new",  "oversized,graphic,premium",
         "Artistic graphic print on premium oversized cut.",
         "images/products/tshirts/c66a22c4711993884665b30a9749a529.jpg",
         {"XS":8,"S":15,"M":18,"L":14,"XL":8}),

        ("Stripe Polo T-Shirt",       "tshirt",         799, 1099, "sale", "polo,stripe,cotton pique",
         "Nautical stripe polo in breathable cotton pique.",
         "images/products/tshirts/df8f78e2ab8c69b897f44ed836c4c7c2.jpg",
         {"XS":6,"S":12,"M":16,"L":10,"XL":5}),
    ]

    for name, cat_key, price, orig, badge, tags, desc, img, stock in products_raw:
        p = Product(name=name, description=desc, price=price,
                    orig_price=orig, badge=badge, tags=tags,
                    image_url=img,
                    category_id=cats[cat_key])
        db.session.add(p)
        db.session.flush()
        for size, qty in stock.items():
            db.session.add(Stock(product_id=p.id, size=size, qty=qty))

    # Admin user
    admin = User(
        name     = "Admin",
        email    = "admin@vesture.com",
        password = bcrypt.generate_password_hash("admin123").decode("utf-8"),
        is_admin = True,
    )
    db.session.add(admin)

    # Demo user
    demo = User(
        name     = "Demo User",
        email    = "demo@vesture.com",
        password = bcrypt.generate_password_hash("demo123").decode("utf-8"),
    )
    db.session.add(demo)
    db.session.commit()
    print("✓ Database seeded.")


# ─────────────────────────────────────────────────────────────
if __name__ == "__main__":
    app = create_app()
    app.run(debug=True)
