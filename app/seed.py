"""Starter data. Edit names/prices to match your real offering."""
from .extensions import db
from .models import StoreType, SubscriptionPlan

STORE_TYPES = [
    ("Grocery", "Kirana, supermarkets and daily needs"),
    ("Clothing", "Apparel, footwear and accessories"),
    ("Electronics", "Mobiles, computers and appliances"),
    ("Pharmacy", "Medicines and health products"),
    ("Restaurant", "Restaurants, cafes and cloud kitchens"),
    ("Other", "Anything else"),
]

# (name, price in Rs, duration in days, trial available)
PLANS = [
    ("Go", "99.00", 30, True),       # Rs 2 trial (TRIAL_AMOUNT in subscription.py)
    ("Growth", "299.00", 30, True),
    ("Pro (Yearly)", "2999.00", 365, False),
]


def seed_all():
    added = 0
    for name, description in STORE_TYPES:
        if not StoreType.query.filter_by(name=name).first():
            db.session.add(StoreType(name=name, description=description))
            added += 1
    for name, price, days, trial in PLANS:
        if not SubscriptionPlan.query.filter_by(name=name).first():
            db.session.add(SubscriptionPlan(
                name=name, price=price, duration_days=days, trial_available=trial
            ))
            added += 1
    db.session.commit()
    return added
