from models import Transaction
from extensions import db


def create_transaction(
    user_id,
    account_id,
    category_id,
    transaction_type,
    amount,
    description,
    transaction_date
):
    new_transaction = Transaction(
        user_id=user_id,
        account_id=account_id,
        category_id=category_id,
        type=transaction_type,
        amount=amount,
        description=description,
        transaction_date=transaction_date
    )

    db.session.add(new_transaction)
    db.session.commit()

    return new_transaction