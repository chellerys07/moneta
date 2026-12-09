from app import app
from extensions import db


with app.app_context():
    columns = db.inspect(db.engine).get_columns("budgets")
    column_names = [column["name"] for column in columns]

    if "currency" not in column_names:
        db.session.execute(
            db.text(
                "ALTER TABLE budgets "
                "ADD COLUMN currency VARCHAR(10) "
                "NOT NULL DEFAULT 'CNY'"
            )
        )
        db.session.commit()
        print("Currency column added successfully!")
    else:
        print("Currency column already exists.")

print("Database update complete!")