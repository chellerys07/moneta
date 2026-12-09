from app import app
from models import User, Category
from seed import create_default_categories
from extensions import db

with app.app_context():
    users = User.query.all()

    for user in users:
        existing_categories = Category.query.filter_by(
            user_id=user.id
        ).count()

        if existing_categories == 0:
            create_default_categories(user.id)
            print(f"Categories created for {user.email}")

        else:
            print(f"Categories already exist for {user.email}")

print("Initialization complete!")