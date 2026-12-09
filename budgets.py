from models import Budget
from extensions import db


def create_budget(
    user_id,
    category_id,
    amount,
    currency,
    period,
    start_date,
    end_date
):
    new_budget = Budget(
        user_id=user_id,
        category_id=category_id,
        amount=amount,
        currency=currency,
        period=period,
        start_date=start_date,
        end_date=end_date
    )

    db.session.add(new_budget)
    db.session.commit()

    return new_budget