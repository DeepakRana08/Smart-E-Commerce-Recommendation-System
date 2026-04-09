from database import db
from flask_login import UserMixin
from datetime import datetime


#  User
class User(UserMixin, db.Model):
    __tablename__ = "users"

    id         = db.Column(db.Integer, primary_key=True)
    name       = db.Column(db.String(120), nullable=False)
    email      = db.Column(db.String(200), unique=True, nullable=False)
    password   = db.Column(db.String(200), nullable=False)
    is_admin   = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    orders     = db.relationship("Order",    back_populates="user", lazy=True)
    favorites  = db.relationship("Favorite", back_populates="user", lazy=True)
    history    = db.relationship("BrowseHistory", back_populates="user", lazy=True)

    def __repr__(self):
        return f"<User {self.email}>"


#  Category  (shirt-formal, pant-casual …)
class Category(db.Model):
    __tablename__ = "categories"

    id    = db.Column(db.Integer, primary_key=True)
    key   = db.Column(db.String(50), unique=True, nullable=False)
    label = db.Column(db.String(100), nullable=False)
    icon  = db.Column(db.String(300), default="")  # image path relative to static/

    products = db.relationship("Product", back_populates="category", lazy=True)

    def __repr__(self):
        return f"<Category {self.key}>"


#  Product
class Product(db.Model):
    __tablename__ = "products"

    id           = db.Column(db.Integer, primary_key=True)
    name         = db.Column(db.String(200), nullable=False)
    description  = db.Column(db.Text, default="")
    price        = db.Column(db.Float, nullable=False)
    orig_price   = db.Column(db.Float, nullable=True)
    badge        = db.Column(db.String(20), default="")
    tags         = db.Column(db.String(300), default="")
    image_url    = db.Column(db.String(300), default="")  # path relative to static/
    category_id  = db.Column(db.Integer, db.ForeignKey("categories.id"), nullable=False)
    created_at   = db.Column(db.DateTime, default=datetime.utcnow)

    category     = db.relationship("Category", back_populates="products")
    stock        = db.relationship("Stock",     back_populates="product",
                                   cascade="all, delete-orphan", lazy=True)
    order_items  = db.relationship("OrderItem", back_populates="product", lazy=True)
    favorites    = db.relationship("Favorite",  back_populates="product", lazy=True)
    history      = db.relationship("BrowseHistory", back_populates="product", lazy=True)

    @property
    def total_stock(self):
        return sum(s.qty for s in self.stock)

    @property
    def tag_list(self):
        return [t.strip() for t in self.tags.split(",") if t.strip()]

    def stock_for(self, size):
        s = next((x for x in self.stock if x.size == size), None)
        return s.qty if s else 0

    @property
    def display_image(self):
        """Return the image path for use with url_for('static', filename=...)"""
        if self.image_url:
            return self.image_url
        if self.category and self.category.icon:
            return self.category.icon
        return "images/placeholder.svg"

    def to_dict(self):
        return {
            "id":          self.id,
            "name":        self.name,
            "description": self.description,
            "price":       self.price,
            "orig_price":  self.orig_price,
            "badge":       self.badge,
            "tags":        self.tag_list,
            "category":    self.category.key if self.category else "",
            "cat_label":   self.category.label if self.category else "",
            "icon":        self.category.icon if self.category else "",
            "image_url":   self.display_image,
            "total_stock": self.total_stock,
            "stock":       {s.size: s.qty for s in self.stock},
        }

    def __repr__(self):
        return f"<Product {self.name}>"


#  Stock  (per product per size)
class Stock(db.Model):
    __tablename__ = "stock"

    id         = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=False)
    size       = db.Column(db.String(5), nullable=False)
    qty        = db.Column(db.Integer, default=0)

    product    = db.relationship("Product", back_populates="stock")

    __table_args__ = (
        db.UniqueConstraint("product_id", "size", name="uq_product_size"),
    )

    def __repr__(self):
        return f"<Stock {self.product_id} {self.size}={self.qty}>"


#  Order + OrderItem
class Order(db.Model):
    __tablename__ = "orders"

    id             = db.Column(db.Integer, primary_key=True)
    user_id        = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    customer_name  = db.Column(db.String(120), nullable=False)
    address        = db.Column(db.Text, nullable=False)
    city           = db.Column(db.String(100), default="")
    pincode        = db.Column(db.String(20),  default="")
    phone          = db.Column(db.String(20),  default="")
    payment_method = db.Column(db.String(30),  default="cod")
    total          = db.Column(db.Float, nullable=False)
    status         = db.Column(db.String(30),  default="processing")
    created_at     = db.Column(db.DateTime,    default=datetime.utcnow)

    user       = db.relationship("User",      back_populates="orders")
    items      = db.relationship("OrderItem", back_populates="order",
                                 cascade="all, delete-orphan", lazy=True)

    def __repr__(self):
        return f"<Order #{self.id} {self.status}>"


class OrderItem(db.Model):
    __tablename__ = "order_items"

    id         = db.Column(db.Integer, primary_key=True)
    order_id   = db.Column(db.Integer, db.ForeignKey("orders.id"),   nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=False)
    size       = db.Column(db.String(5), nullable=False)
    qty        = db.Column(db.Integer,   default=1)
    price      = db.Column(db.Float,     nullable=False)

    order   = db.relationship("Order",   back_populates="items")
    product = db.relationship("Product", back_populates="order_items")

    def __repr__(self):
        return f"<OrderItem order={self.order_id} product={self.product_id}>"


#  Favorite
class Favorite(db.Model):
    __tablename__ = "favorites"

    id         = db.Column(db.Integer, primary_key=True)
    user_id    = db.Column(db.Integer, db.ForeignKey("users.id"),    nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    user    = db.relationship("User",    back_populates="favorites")
    product = db.relationship("Product", back_populates="favorites")

    __table_args__ = (
        db.UniqueConstraint("user_id", "product_id", name="uq_user_fav"),
    )


#  Browse History
class BrowseHistory(db.Model):
    __tablename__ = "browse_history"

    id         = db.Column(db.Integer, primary_key=True)
    user_id    = db.Column(db.Integer, db.ForeignKey("users.id"),    nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=False)
    views      = db.Column(db.Integer, default=1)
    last_seen  = db.Column(db.DateTime, default=datetime.utcnow)

    user    = db.relationship("User",    back_populates="history")
    product = db.relationship("Product", back_populates="history")

    __table_args__ = (
        db.UniqueConstraint("user_id", "product_id", name="uq_user_history"),
    )
