from app import app
from models import Account, User
from extensions import db

with app.app_context():
    user = User.query.filter_by(
        email="abcd@gmail.com"
    ).first()

    if user:
        alipay_accounts = Account.query.filter_by(
            user_id=user.id,
            name="Alipay"
        ).order_by(Account.id.asc()).all()

        for account in alipay_accounts[1:]:
            db.session.delete(account)

        db.session.commit()

        print("Cleanup complete!")
        print(
            "Remaining Alipay accounts:",
            Account.query.filter_by(
                user_id=user.id,
                name="Alipay"
            ).count()
        )
    else:
        print("User not found.")