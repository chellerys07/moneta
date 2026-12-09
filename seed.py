from models import Category
from extensions import db

DEFAULT_CATEGORIES = {
    "expense": [
        "Food & Dining",
        "Transportation",
        "Shopping",
        "Education",
        "Entertainment",
        "Healthcare",
        "Housing",
        "Utilities",
        "Other Expense"
    ],

    "income": [
        "Salary",
        "Allowance",
        "Freelance",
        "Investment",
        "Gift",
        "Other Income"
    ]
}


def create_default_categories(user_id):
    for category_type, category_names in DEFAULT_CATEGORIES.items():
        for category_name in category_names:
            category = Category(
                user_id=user_id,
                name=category_name,
                type=category_type,
                is_default=True
            )

            db.session.add(category)

    db.session.commit()