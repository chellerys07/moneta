from models import Account
from extensions import db


def create_account(user_id, name, account_type, opening_balance, currency):
    new_account = Account(
        user_id=user_id,
        name=name,
        account_type=account_type,
        opening_balance=opening_balance,
        currency=currency
    )

    db.session.add(new_account)
    db.session.commit()

    return new_account