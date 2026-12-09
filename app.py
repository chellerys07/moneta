from flask import Flask, render_template, request, session, redirect, url_for, abort
import hmac
import secrets
from werkzeug.security import generate_password_hash, check_password_hash
from config import Config
from extensions import db
from models import (
    Account,
    User,
    Transaction,
    Category,
    Budget,
    SavingsGoal,
    GoalContribution
)
from seed import create_default_categories
from decimal import Decimal, InvalidOperation
from accounts import create_account
from transactions import create_transaction
from datetime import date, datetime, timedelta
from budgets import create_budget
from savings import create_savings_goal, add_contribution

app = Flask(__name__, instance_relative_config=True)

# Load application settings
app.config.from_object(Config)

# Connect the database to Flask
db.init_app(app)

import secrets
import hmac

def get_csrf_token():
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": get_csrf_token}


@app.before_request
def protect_against_csrf():
    if request.method == "POST":
        expected = session.get("_csrf_token", "")
        submitted = request.form.get("csrf_token", "")

        if not expected or not submitted or not hmac.compare_digest(expected, submitted):
            abort(400, description="Invalid CSRF token. Please reload the page.")


# Session-bound synchronizer token required for every state-changing POST.
def get_csrf_token():
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": get_csrf_token}


@app.before_request
def protect_against_csrf():
    if request.method == "POST":
        expected = session.get("_csrf_token", "")
        submitted = request.form.get("csrf_token", "")
        if not expected or not submitted or not hmac.compare_digest(expected, submitted):
            abort(400, description="Your form session expired or the security token was invalid. Please reload the page and try again.")


@app.route("/")
def index():
    return redirect(url_for("register"))


@app.route("/register", methods=["GET", "POST"])
def register():
    error = None

    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")

        if not full_name or not email or not password:
            error = "All fields are required!"

        elif len(password) < 8:
            error = "Password must be at least 8 characters!"

        else:
            existing_user = User.query.filter_by(email=email).first()

            if existing_user:
                error = "Email already registered. Please log in."

            else:
                hashed_password = generate_password_hash(password)

                new_user = User(
                    full_name=full_name,
                    email=email,
                    password_hash=hashed_password
                )

                db.session.add(new_user)
                db.session.commit()

                create_default_categories(new_user.id)

                return redirect(url_for("login"))

    return render_template("auth/register.html", error=error)


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None

    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")

        user = User.query.filter_by(email=email).first()
 
        if not user:
            error = "Email is not registered. Please sign up first."

        elif not check_password_hash(user.password_hash, password):
            error = "Incorrect password. Please try again."

        else:
            # Discard any previous session data before establishing a new login.
            session.clear()
            session["user_id"] = user.id
            session.permanent = True
            return redirect(url_for("dashboard"))

    return render_template("auth/login.html", error=error)


@app.route("/dashboard")
def dashboard():
    if "user_id" not in session:
        return redirect(url_for("login"))

    user_id = session["user_id"]
    user = User.query.get(user_id)
    today = date.today()

    accounts = Account.query.filter_by(user_id=user_id).order_by(Account.id.asc()).all()
    transactions = Transaction.query.filter_by(user_id=user_id).order_by(
        Transaction.transaction_date.desc(), Transaction.id.desc()
    ).all()

    financial_summary = {}
    accounts_by_id = {}
    account_balances = {}

    for account in accounts:
        currency = account.currency
        accounts_by_id[account.id] = account
        account_balances[account.id] = Decimal(account.opening_balance or 0)
        financial_summary.setdefault(currency, {
            "balance": Decimal("0.00"),
            "income": Decimal("0.00"),
            "expenses": Decimal("0.00")
        })
        financial_summary[currency]["balance"] += Decimal(account.opening_balance or 0)

    for transaction in transactions:
        account = accounts_by_id.get(transaction.account_id)
        if not account:
            continue
        currency = account.currency
        amount = Decimal(transaction.amount or 0)
        if transaction.type == "income":
            financial_summary[currency]["income"] += amount
            financial_summary[currency]["balance"] += amount
            account_balances[account.id] += amount
        elif transaction.type == "expense":
            financial_summary[currency]["expenses"] += amount
            financial_summary[currency]["balance"] -= amount
            account_balances[account.id] -= amount

    for summary in financial_summary.values():
        summary["net_cash_flow"] = summary["income"] - summary["expenses"]

    recent_transactions = transactions[:5]

    # Active budget preview
    categories = {c.id: c.name for c in Category.query.filter_by(user_id=user_id).all()}
    active_budgets = Budget.query.filter(
        Budget.user_id == user_id,
        Budget.start_date <= today,
        Budget.end_date >= today
    ).order_by(Budget.end_date.asc()).all()
    budget_preview = []
    for budget in active_budgets[:4]:
        spent = sum((
            Decimal(t.amount or 0) for t in Transaction.query.filter(
                Transaction.user_id == user_id,
                Transaction.type == "expense",
                Transaction.category_id == budget.category_id,
                Transaction.transaction_date >= budget.start_date,
                Transaction.transaction_date <= budget.end_date,
                Transaction.account_id.in_([a.id for a in accounts if a.currency == budget.currency])
            ).all()
        ), Decimal("0.00")) if accounts else Decimal("0.00")
        pct = (spent / Decimal(budget.amount) * 100) if budget.amount else Decimal("0")
        budget_preview.append({
            "name": categories.get(budget.category_id, "Overall budget"),
            "currency": budget.currency,
            "limit": budget.amount,
            "spent": spent,
            "remaining": Decimal(budget.amount) - spent,
            "percentage": float(pct),
            "bar_width": min(float(pct), 100)
        })

    # Savings goals preview
    goals = SavingsGoal.query.filter_by(user_id=user_id).order_by(
        SavingsGoal.deadline.asc()
    ).limit(4).all()
    goal_preview = []
    for goal in goals:
        target = Decimal(goal.target_amount or 0)
        saved = Decimal(goal.current_amount or 0)
        remaining = max(target - saved, Decimal("0"))
        goal_preview.append({
            "name": goal.name, "currency": goal.currency,
            "target": target, "saved": saved, "remaining": remaining,
            "percentage": min(float(saved / target * 100), 100) if target else 0,
            "deadline": goal.deadline
        })

    # Six-month income and expense overview, grouped by the user's account currencies
    chart_currency = accounts[0].currency if accounts else None
    monthly_data = []
    category_totals = {}
    forecast_amount = None
    forecast_label = None
    anomaly_preview = []
    dashboard_insights = []

    if chart_currency:
        currency_account_ids = [a.id for a in accounts if a.currency == chart_currency]
        month_start = today.replace(day=1)
        for offset in range(5, -1, -1):
            month_index = month_start.month - 1 - offset
            year = month_start.year + month_index // 12
            month = month_index % 12 + 1
            first_day = date(year, month, 1)
            last_day = date(year + (month == 12), 1 if month == 12 else month + 1, 1) - timedelta(days=1)
            rows = [t for t in transactions if t.account_id in currency_account_ids
                    and first_day <= t.transaction_date <= last_day]
            income = sum((Decimal(t.amount or 0) for t in rows if t.type == "income"), Decimal("0"))
            expenses = sum((Decimal(t.amount or 0) for t in rows if t.type == "expense"), Decimal("0"))
            monthly_data.append({"label": first_day.strftime("%b"), "income": float(income), "expenses": float(expenses)})
            for t in rows:
                if t.type == "expense":
                    category_name = categories.get(t.category_id, "Other")
                    category_totals[category_name] = category_totals.get(category_name, 0) + float(t.amount or 0)

        completed_months = []
        for offset in (3, 2, 1):
            month_index = month_start.month - 1 - offset
            year = month_start.year + month_index // 12
            month = month_index % 12 + 1
            first_day = date(year, month, 1)
            last_day = date(year + (month == 12), 1 if month == 12 else month + 1, 1) - timedelta(days=1)
            total = sum((Decimal(t.amount or 0) for t in transactions
                         if t.account_id in currency_account_ids and t.type == "expense"
                         and first_day <= t.transaction_date <= last_day), Decimal("0"))
            completed_months.append(total)
        if any(completed_months):
            forecast_amount = float(completed_months[0] * Decimal("0.2") +
                                    completed_months[1] * Decimal("0.3") +
                                    completed_months[2] * Decimal("0.5"))
            next_month = month_start.month % 12 + 1
            next_year = month_start.year + (month_start.month == 12)
            forecast_label = date(next_year, next_month, 1).strftime("%B %Y")

        # Lightweight anomaly preview: unusually large expenses against category history
        cutoff = today - timedelta(days=30)
        by_category = {}
        for t in transactions:
            if t.account_id in currency_account_ids and t.type == "expense":
                by_category.setdefault(t.category_id, []).append(t)
        for cat_id, rows in by_category.items():
            older = [Decimal(t.amount or 0) for t in rows if t.transaction_date < cutoff]
            for t in rows:
                amount = Decimal(t.amount or 0)
                if t.transaction_date >= cutoff and len(older) >= 5:
                    average = sum(older, Decimal("0")) / len(older)
                    if average > 0 and amount > average * 2:
                        anomaly_preview.append({
                            "date": t.transaction_date, "description": t.description or categories.get(cat_id, "Expense"),
                            "amount": amount, "currency": chart_currency,
                            "category": categories.get(cat_id, "Expense")
                        })
        anomaly_preview.sort(key=lambda x: x["date"], reverse=True)
        anomaly_preview = anomaly_preview[:3]

        # Short cash-flow insight
        recent_cutoff = today - timedelta(days=30)
        prior_cutoff = today - timedelta(days=60)
        recent_expenses = sum((Decimal(t.amount or 0) for t in transactions
                               if t.account_id in currency_account_ids and t.type == "expense"
                               and t.transaction_date >= recent_cutoff), Decimal("0"))
        prior_expenses = sum((Decimal(t.amount or 0) for t in transactions
                              if t.account_id in currency_account_ids and t.type == "expense"
                              and prior_cutoff <= t.transaction_date < recent_cutoff), Decimal("0"))
        if prior_expenses > 0 and recent_expenses > prior_expenses * Decimal("1.2"):
            dashboard_insights.append({
                "type": "warning", "title": "Spending has increased",
                "message": "Your expenses over the last 30 days are higher than the previous 30 days."
            })
        for item in budget_preview:
            if item["percentage"] >= 80:
                dashboard_insights.append({
                    "type": "warning", "title": f'{item["name"]} budget is nearly used',
                    "message": f'{item["percentage"]:.0f}% of this budget has been spent.'
                })
        if not dashboard_insights:
            dashboard_insights.append({
                "type": "info", "title": "You're all caught up",
                "message": "No major spending warnings were detected from your recent data."
            })

    top_categories = sorted(
        [{"name": name, "amount": amount} for name, amount in category_totals.items()],
        key=lambda x: x["amount"], reverse=True
    )[:5]

    return render_template(
        "dashboard.html",
        user=user, financial_summary=financial_summary,
        recent_transactions=recent_transactions, accounts=accounts,
        accounts_by_id=accounts_by_id, account_balances=account_balances,
        budget_preview=budget_preview, goal_preview=goal_preview,
        monthly_data=monthly_data, chart_currency=chart_currency,
        top_categories=top_categories, forecast_amount=forecast_amount,
        forecast_label=forecast_label, anomaly_preview=anomaly_preview,
        dashboard_insights=dashboard_insights
    )


@app.route("/accounts", methods=["GET", "POST"])
def accounts_page():
    if "user_id" not in session:
        return redirect(url_for("login"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        account_type = request.form.get("account_type")
        currency = request.form.get("currency")

        try:
            opening_balance = Decimal(
                request.form.get("opening_balance", "")
            )
        except InvalidOperation:
            return "Invalid opening balance!"

        if not name or opening_balance < 0:
            return "Please enter valid account details!"

        if account_type not in ["cash", "bank", "e-wallet", "other"]:
            return "Invalid account type!"

        if currency not in ["CNY", "IDR", "USD"]:
            return "Invalid currency!"

        create_account(
            user_id=session["user_id"],
            name=name,
            account_type=account_type,
            opening_balance=opening_balance,
            currency=currency
        )

        return redirect(url_for("accounts_page"))

    user_accounts = Account.query.filter_by(
        user_id=session["user_id"]
    ).all()

    account_count = len(user_accounts)

    
    account_balances = {}
    balances_by_currency = {}

    for account in user_accounts:
        balance = Decimal(account.opening_balance or 0)

        account_transactions = Transaction.query.filter_by(
            account_id=account.id,
            user_id=session["user_id"]
        ).all()

        for transaction in account_transactions:
            if transaction.type == "income":
                balance += transaction.amount
            elif transaction.type == "expense":
                balance -= transaction.amount

        account_balances[account.id] = balance

        currency = account.currency

        if currency not in balances_by_currency:
            balances_by_currency[currency] = Decimal("0.00")

        balances_by_currency[currency] += balance


    return render_template(
        "accounts.html",
        accounts=user_accounts,
        account_count=account_count,
        balances_by_currency=balances_by_currency,
        account_balances=account_balances
    )


@app.route("/budgets", methods=["GET", "POST"])
def budgets_page():
    if "user_id" not in session:
        return redirect(url_for("login"))

    user_id = session["user_id"]

    if request.method == "POST":
        try:
            category_id = int(request.form.get("category_id", ""))
        except (TypeError, ValueError):
            return "Invalid expense category!"
        period = request.form.get("period")
        currency = request.form.get("currency")

        try:
            amount = Decimal(request.form.get("amount", ""))

            if not amount.is_finite() or amount <= 0:
                return "Budget amount must be greater than zero!"

            today = datetime.today().date()

            if period == "weekly":
                start_date = today
                end_date = today + timedelta(days=6)

            elif period == "monthly":
                start_date = today.replace(day=1)

                if today.month == 12:
                    next_month = today.replace(
                        year=today.year + 1,
                        month=1,
                        day=1
                    )
                else:
                    next_month = today.replace(
                        month=today.month + 1,
                        day=1
                    )

                end_date = next_month - timedelta(days=1)

            elif period == "yearly":
                start_date = today.replace(month=1, day=1)
                end_date = today.replace(month=12, day=31)

            elif period == "custom":
                start_date = datetime.strptime(
                    request.form.get("start_date", ""),
                    "%Y-%m-%d"
                ).date()

                end_date = datetime.strptime(
                    request.form.get("end_date", ""),
                    "%Y-%m-%d"
                ).date()

                if start_date > end_date:
                    return "Start date cannot be after end date!"

            else:
                return "Invalid budget period!"

        except (InvalidOperation, ValueError):
            return "Invalid budget details!"

        category = Category.query.filter_by(
            id=category_id,
            user_id=user_id,
            type="expense"
        ).first()

        if not category:
            return "Invalid expense category!"

        if amount <= 0 or start_date > end_date:
            return "Please enter valid budget details!"

        if period not in ["weekly", "monthly", "yearly", "custom"]:
            return "Invalid budget period!"

        if currency not in ["CNY", "IDR", "USD"]:
            return "Invalid currency!"

        create_budget(
            user_id=user_id,
            category_id=category.id,
            amount=amount,
            currency=currency,
            period=period,
            start_date=start_date,
            end_date=end_date
        )

        return redirect(url_for("budgets_page"))

    expense_categories = Category.query.filter_by(
        user_id=user_id,
        type="expense"
    ).all()

    user_budgets = Budget.query.filter_by(
        user_id=user_id
    ).order_by(
        Budget.start_date.desc()
    ).all()

    category_by_id = {
        category.id: category
        for category in expense_categories
    }

    budget_details = []

    for budget in user_budgets:

        matching_transactions = Transaction.query.join(
            Account,
            Transaction.account_id == Account.id
        ).filter(
            Transaction.user_id == user_id,
            Account.user_id == user_id,
            Transaction.category_id == budget.category_id,
            Transaction.type == "expense",
            Transaction.transaction_date >= budget.start_date,
            Transaction.transaction_date <= budget.end_date,
            Account.currency == budget.currency
        ).all()

        spent = sum(
            (transaction.amount for transaction in matching_transactions),
            Decimal("0.00")
        )

        remaining = budget.amount - spent

        percentage = (
            spent / budget.amount * Decimal("100")
        )

        budget_details.append({
            "budget": budget,
            "category_name": category_by_id[budget.category_id].name,
            "spent": spent,
            "remaining": remaining,
            "percentage": percentage,
            "bar_width": min(float(percentage), 100),
            "bar_class": (
                "danger" if percentage >= 80
                else "warning" if percentage >= 60
                else "success"
            )
        })

    return render_template(
        "budgets.html",
        categories=expense_categories,
        budget_details=budget_details
    )


@app.route("/budgets/delete/<int:budget_id>", methods=["POST"])
def delete_budget(budget_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    budget = Budget.query.filter_by(
        id=budget_id,
        user_id=session["user_id"]
    ).first()

    if not budget:
        return "Budget not found!", 404

    db.session.delete(budget)
    db.session.commit()

    return redirect(url_for("budgets_page"))


@app.route("/savings-goals", methods=["GET", "POST"])
def savings_goals_page():
    if "user_id" not in session:
        return redirect(url_for("login"))

    user_id = session["user_id"]

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        currency = request.form.get("currency")

        try:
            target_amount = Decimal(request.form.get("target_amount", ""))
            deadline = datetime.strptime(
                request.form.get("deadline", ""),
                "%Y-%m-%d"
            ).date()
        except (InvalidOperation, ValueError):
            return "Invalid savings goal details!"

        if not name or not target_amount.is_finite() or target_amount <= 0:
            return "Please enter valid savings goal details!"

        if currency not in ["CNY", "IDR", "USD"]:
            return "Invalid currency!"

        create_savings_goal(
            user_id=user_id,
            name=name,
            target_amount=target_amount,
            currency=currency,
            deadline=deadline
        )

        return redirect(url_for("savings_goals_page"))

    goals = SavingsGoal.query.filter_by(
        user_id=user_id
    ).order_by(
        SavingsGoal.deadline.asc()
    ).all()

    today = date.today()
    month_start = today.replace(day=1)

    # Calculate each goal's remaining amount and monthly requirement.
    goal_calculations = {}
    total_required_by_currency = {}

    for goal in goals:
        remaining = max(
            goal.target_amount - goal.current_amount,
            Decimal("0.00")
        )

        if goal.deadline:
            months_remaining = (
                (goal.deadline.year - today.year) * 12
                + goal.deadline.month - today.month
            )

            if goal.deadline.day > today.day:
                months_remaining += 1

            if goal.deadline >= today:
                months_remaining = max(months_remaining, 1)
                required_monthly = remaining / Decimal(months_remaining)
            else:
                required_monthly = remaining
        else:
            months_remaining = None
            required_monthly = None

        goal_calculations[goal.id] = {
            "remaining": remaining,
            "months_remaining": months_remaining,
            "required_monthly": required_monthly
        }

        # Sum requirements only for goals with a future/current deadline.
        if goal.deadline and goal.deadline >= today and remaining > 0:
            total_required_by_currency[goal.currency] = (
                total_required_by_currency.get(
                    goal.currency, Decimal("0.00")
                ) + required_monthly
            )

    # Calculate this month's income and expenses once per currency.
    monthly_surplus_by_currency = {}
    currencies = {goal.currency for goal in goals}

    for currency in currencies:
        monthly_transactions = Transaction.query.join(
            Account,
            Transaction.account_id == Account.id
        ).filter(
            Transaction.user_id == user_id,
            Account.user_id == user_id,
            Account.currency == currency,
            Transaction.transaction_date >= month_start,
            Transaction.transaction_date <= today
        ).all()

        monthly_income = sum(
            (
                transaction.amount
                for transaction in monthly_transactions
                if transaction.type == "income"
            ),
            Decimal("0.00")
        )

        monthly_expenses = sum(
            (
                transaction.amount
                for transaction in monthly_transactions
                if transaction.type == "expense"
            ),
            Decimal("0.00")
        )

        monthly_surplus_by_currency[currency] = (
            monthly_income - monthly_expenses
        )

    # Determine each goal's status against the combined requirement
    # for all active goals using the same currency.
    goal_details = []

    for goal in goals:
        calculation = goal_calculations[goal.id]
        remaining = calculation["remaining"]
        months_remaining = calculation["months_remaining"]
        required_monthly = calculation["required_monthly"]
        monthly_surplus = monthly_surplus_by_currency.get(
            goal.currency, Decimal("0.00")
        )
        total_required_monthly = total_required_by_currency.get(
            goal.currency, Decimal("0.00")
        )

        if remaining <= 0:
            status = "Completed"
        elif goal.deadline and goal.deadline < today:
            status = "Overdue"
        elif required_monthly is None:
            status = "No Deadline"
        elif monthly_surplus >= total_required_monthly:
            status = "On Track"
        else:
            status = "Needs Attention"

        goal_details.append({
            "goal": goal,
            "remaining": remaining,
            "months_remaining": months_remaining,
            "required_monthly": required_monthly,
            "status": status,
            "monthly_surplus": monthly_surplus,
            "total_required_monthly": total_required_monthly
        })

    contributions_by_goal = {}

    for goal in goals:
        contributions_by_goal[goal.id] = GoalContribution.query.filter_by(
            goal_id=goal.id
        ).order_by(
            GoalContribution.contribution_date.desc(),
            GoalContribution.id.desc()
        ).all()

    return render_template(
        "savings_goals.html",
        goals=goals,
        contributions_by_goal=contributions_by_goal,
        goal_details=goal_details
    )


@app.route(
    "/savings-goals/<int:goal_id>/contribute",
    methods=["POST"]
)
def contribute_to_goal(goal_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    goal = SavingsGoal.query.filter_by(
        id=goal_id,
        user_id=session["user_id"]
    ).first_or_404()

    try:
        amount = Decimal(request.form.get("amount", ""))

        contribution_date = datetime.strptime(
            request.form.get("contribution_date", ""),
            "%Y-%m-%d"
        ).date()

    except (InvalidOperation, ValueError):
        return "Invalid contribution details!"

    if not amount.is_finite() or amount <= 0:
        return "Contribution must be greater than zero!"

    add_contribution(
        goal=goal,
        amount=amount,
        contribution_date=contribution_date
    )

    return redirect(url_for("savings_goals_page"))


@app.route("/transactions", methods=["GET", "POST"])
def transactions_page():
    if "user_id" not in session:
        return redirect(url_for("login"))

    user_id = session["user_id"]

    if request.method == "POST":
        try:
            account_id = int(request.form.get("account_id", ""))
            category_id = int(request.form.get("category_id", ""))
        except (TypeError, ValueError):
            return "Invalid account or category!"
        transaction_type = request.form.get("type")
        description = request.form.get("description", "").strip()

        try:
            amount = Decimal(request.form.get("amount", ""))
            transaction_date = datetime.strptime(
                request.form.get("transaction_date", ""),
                "%Y-%m-%d"
            ).date()
        except (InvalidOperation, ValueError):
            return "Invalid amount or transaction date!"

        if amount <= 0:
            return "Amount must be greater than zero!"

        if transaction_type not in ["income", "expense"]:
            return "Invalid transaction type!"

        account = Account.query.filter_by(
            id=account_id,
            user_id=user_id
        ).first()

        category = Category.query.filter_by(
            id=category_id,
            user_id=user_id,
            type=transaction_type
        ).first()

        if not account or not category:
            return "Invalid account or category!"

        create_transaction(
            user_id=user_id,
            account_id=account.id,
            category_id=category.id,
            transaction_type=transaction_type,
            amount=amount,
            description=description,
            transaction_date=transaction_date
        )

        return redirect(url_for("transactions_page"))

    user_accounts = Account.query.filter_by(
        user_id=user_id
    ).all()

    if not user_accounts:
        return render_template("errors/no_accounts.html")

    user_transactions = Transaction.query.filter_by(
        user_id=user_id
    ).order_by(
        Transaction.transaction_date.desc(),
        Transaction.id.desc()
    ).all()

    user_categories = Category.query.filter_by(
        user_id=user_id
    ).all()

    return render_template(
        "transactions.html",
        accounts=user_accounts,
        categories=user_categories,
        transactions=user_transactions,
        today=datetime.today().strftime("%Y-%m-%d")
    )


@app.route("/accounts/delete/<int:account_id>", methods=["POST"])
def delete_account(account_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    account = Account.query.filter_by(
        id=account_id,
        user_id=session["user_id"]
    ).first_or_404()

    if Transaction.query.filter_by(account_id=account.id).first():
        return "Cannot delete an account that has transactions."

    db.session.delete(account)
    db.session.commit()

    return redirect(url_for("accounts_page"))



@app.route("/transactions/delete/<int:transaction_id>", methods=["POST"])
def delete_transaction(transaction_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    transaction = Transaction.query.filter_by(
        id=transaction_id,
        user_id=session["user_id"]
    ).first_or_404()

    db.session.delete(transaction)
    db.session.commit()

    return redirect(url_for("transactions_page"))



@app.route("/transactions/edit/<int:transaction_id>", methods=["GET", "POST"])
def edit_transaction(transaction_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    user_id = session["user_id"]

    transaction = Transaction.query.filter_by(
        id=transaction_id,
        user_id=user_id
    ).first_or_404()

    if request.method == "POST":
        try:
            account_id = int(request.form.get("account_id", ""))
            category_id = int(request.form.get("category_id", ""))
        except (TypeError, ValueError):
            return "Invalid account or category!"
        transaction_type = request.form.get("type")
        description = request.form.get("description", "").strip()

        try:
            amount = Decimal(request.form.get("amount", ""))
            transaction_date = datetime.strptime(
                request.form.get("transaction_date", ""),
                "%Y-%m-%d"
            ).date()
        except (InvalidOperation, ValueError):
            return "Invalid amount or transaction date!"

        account = Account.query.filter_by(
            id=account_id,
            user_id=user_id
        ).first()

        category = Category.query.filter_by(
            id=category_id,
            user_id=user_id,
            type=transaction_type
        ).first()

        if not account or not category:
            return "Invalid account or category!"

        if amount <= 0 or transaction_type not in ["income", "expense"]:
            return "Invalid transaction details!"

        transaction.account_id = account.id
        transaction.category_id = category.id
        transaction.type = transaction_type
        transaction.amount = amount
        transaction.description = description
        transaction.transaction_date = transaction_date

        db.session.commit()

        return redirect(url_for("transactions_page"))

    user_accounts = Account.query.filter_by(user_id=user_id).all()
    user_categories = Category.query.filter_by(user_id=user_id).all()

    return render_template(
        "edit_transaction.html",
        transaction=transaction,
        accounts=user_accounts,
        categories=user_categories
    )


@app.route("/analytics")
def analytics_page():
    if "user_id" not in session:
        return redirect(url_for("login"))

    user_id = session["user_id"]
    accounts = Account.query.filter_by(user_id=user_id).all()
    currencies = sorted({account.currency for account in accounts})

    selected_currency = request.args.get("currency")
    if selected_currency not in currencies:
        selected_currency = currencies[0] if currencies else "CNY"

    today = date.today()
    month_starts = []
    year, month = today.year, today.month

    # Build the current month plus the previous five calendar months.
    for _ in range(6):
        month_starts.append(date(year, month, 1))
        if month == 1:
            year, month = year - 1, 12
        else:
            month -= 1
    month_starts.reverse()

    start_date = month_starts[0]
    transactions = Transaction.query.join(
        Account,
        Transaction.account_id == Account.id
    ).filter(
        Transaction.user_id == user_id,
        Account.user_id == user_id,
        Account.currency == selected_currency,
        Transaction.transaction_date >= start_date,
        Transaction.transaction_date <= today
    ).order_by(Transaction.transaction_date.asc()).all()

    monthly_data = []
    monthly_totals = {
        month_start.strftime("%Y-%m"): {
            "income": Decimal("0.00"),
            "expenses": Decimal("0.00")
        }
        for month_start in month_starts
    }

    category_totals = {}
    category_names = {
        category.id: category.name
        for category in Category.query.filter_by(user_id=user_id).all()
    }

    for transaction in transactions:
        key = transaction.transaction_date.strftime("%Y-%m")
        amount = Decimal(transaction.amount)

        if transaction.type == "income":
            monthly_totals[key]["income"] += amount
        elif transaction.type == "expense":
            monthly_totals[key]["expenses"] += amount
            category_name = category_names.get(
                transaction.category_id, "Uncategorized"
            )
            category_totals[category_name] = (
                category_totals.get(category_name, Decimal("0.00")) + amount
            )

    for month_start in month_starts:
        key = month_start.strftime("%Y-%m")
        totals = monthly_totals[key]
        monthly_data.append({
            "label": month_start.strftime("%b %Y"),
            "income": float(totals["income"]),
            "expenses": float(totals["expenses"]),
            "net": float(totals["income"] - totals["expenses"])
        })

    sorted_categories = sorted(
        category_totals.items(),
        key=lambda item: item[1],
        reverse=True
    )

    total_income = sum(
        (item["income"] for item in monthly_data), 0.0
    )
    total_expenses = sum(
        (item["expenses"] for item in monthly_data), 0.0
    )

    return render_template(
        "analytics.html",
        currencies=currencies,
        selected_currency=selected_currency,
        monthly_data=monthly_data,
        category_labels=[item[0] for item in sorted_categories],
        category_values=[float(item[1]) for item in sorted_categories],
        total_income=total_income,
        total_expenses=total_expenses,
        net_cash_flow=total_income - total_expenses
    )



@app.route("/forecast")
def forecast_page():
    if "user_id" not in session:
        return redirect(url_for("login"))

    user_id = session["user_id"]
    accounts = Account.query.filter_by(user_id=user_id).all()
    currencies = sorted({account.currency for account in accounts})

    selected_currency = request.args.get("currency")
    if selected_currency not in currencies:
        selected_currency = currencies[0] if currencies else "CNY"

    # Forecast the next month using the three most recently completed months.
    today = date.today()
    current_month_start = today.replace(day=1)

    month_starts = []
    year, month = current_month_start.year, current_month_start.month

    for _ in range(3):
        if month == 1:
            year, month = year - 1, 12
        else:
            month -= 1
        month_starts.append(date(year, month, 1))

    month_starts.reverse()

    monthly_expenses = []
    for month_start in month_starts:
        if month_start.month == 12:
            next_month_start = date(month_start.year + 1, 1, 1)
        else:
            next_month_start = date(month_start.year, month_start.month + 1, 1)

        month_end = next_month_start - timedelta(days=1)

        total = db.session.query(
            db.func.coalesce(db.func.sum(Transaction.amount), 0)
        ).join(
            Account,
            Transaction.account_id == Account.id
        ).filter(
            Transaction.user_id == user_id,
            Account.user_id == user_id,
            Account.currency == selected_currency,
            Transaction.type == "expense",
            Transaction.transaction_date >= month_start,
            Transaction.transaction_date <= month_end
        ).scalar()

        monthly_expenses.append({
            "label": month_start.strftime("%b %Y"),
            "amount": float(total or 0)
        })

    # Weighted Moving Average: oldest 20%, middle 30%, latest 50%.
    forecast_amount = (
        monthly_expenses[0]["amount"] * 0.2
        + monthly_expenses[1]["amount"] * 0.3
        + monthly_expenses[2]["amount"] * 0.5
    )

    if current_month_start.month == 12:
        forecast_month = date(current_month_start.year + 1, 1, 1)
    else:
        forecast_month = date(current_month_start.year, current_month_start.month + 1, 1)

    return render_template(
        "forecast.html",
        currencies=currencies,
        selected_currency=selected_currency,
        monthly_expenses=monthly_expenses,
        forecast_amount=forecast_amount,
        forecast_month_label=forecast_month.strftime("%B %Y")
    )



@app.route("/anomalies")
def anomalies_page():
    if "user_id" not in session:
        return redirect(url_for("login"))

    user_id = session["user_id"]
    accounts = Account.query.filter_by(user_id=user_id).all()
    currencies = sorted({account.currency for account in accounts})

    selected_currency = request.args.get("currency")
    if selected_currency not in currencies:
        selected_currency = currencies[0] if currencies else "CNY"

    today = date.today()
    display_start = today - timedelta(days=90)

    # Read this user's expenses in the selected currency, oldest first.
    expense_transactions = Transaction.query.join(
        Account,
        Transaction.account_id == Account.id
    ).filter(
        Transaction.user_id == user_id,
        Account.user_id == user_id,
        Account.currency == selected_currency,
        Transaction.type == "expense"
    ).order_by(
        Transaction.transaction_date.asc(),
        Transaction.id.asc()
    ).all()

    category_names = {
        category.id: category.name
        for category in Category.query.filter_by(user_id=user_id).all()
    }

    # Keep separate historical baselines for each category.
    history_by_category = {}
    anomaly_details = []

    for transaction in expense_transactions:
        category_id = transaction.category_id
        category_history = history_by_category.setdefault(category_id, [])

        amount = float(transaction.amount)
        baseline_count = len(category_history)

        # Only evaluate recent transactions, using earlier transactions
        # as the baseline to avoid comparing a transaction with the future.
        if transaction.transaction_date >= display_start and baseline_count >= 5:
            average = sum(category_history) / baseline_count

            if baseline_count >= 2:
                variance = sum(
                    (value - average) ** 2 for value in category_history
                ) / (baseline_count - 1)
                standard_deviation = variance ** 0.5
            else:
                standard_deviation = 0.0

            if standard_deviation > 0:
                z_score = (amount - average) / standard_deviation
                is_anomaly = z_score > 2
            else:
                # When historical spending is constant, a value more than
                # twice that baseline is treated as unusual.
                z_score = None
                is_anomaly = average > 0 and amount > average * 2

            if is_anomaly:
                anomaly_details.append({
                    "transaction": transaction,
                    "category_name": category_names.get(
                        category_id, "Uncategorized"
                    ),
                    "average": average,
                    "z_score": z_score,
                    "baseline_count": baseline_count,
                    "currency": selected_currency
                })

        # Add the current transaction only after evaluating it.
        category_history.append(amount)

    anomaly_details.sort(
        key=lambda item: item["transaction"].transaction_date,
        reverse=True
    )

    return render_template(
        "anomalies.html",
        currencies=currencies,
        selected_currency=selected_currency,
        anomaly_details=anomaly_details,
        display_start=display_start,
        today=today
    )




@app.route("/insights")
def insights_page():
    if "user_id" not in session:
        return redirect(url_for("login"))

    user_id = session["user_id"]
    today = date.today()
    recent_start = today - timedelta(days=29)
    previous_start = today - timedelta(days=59)
    previous_end = recent_start - timedelta(days=1)

    accounts = Account.query.filter_by(user_id=user_id).all()
    currencies = sorted({account.currency for account in accounts})
    account_currency = {account.id: account.currency for account in accounts}
    category_names = {
        category.id: category.name
        for category in Category.query.filter_by(user_id=user_id).all()
    }

    insights = []
    transaction_rows = Transaction.query.join(
        Account, Transaction.account_id == Account.id
    ).filter(
        Transaction.user_id == user_id,
        Account.user_id == user_id,
        Transaction.transaction_date >= previous_start,
        Transaction.transaction_date <= today
    ).order_by(Transaction.transaction_date.asc()).all()

    for currency in currencies:
        current_expenses = Decimal("0.00")
        previous_expenses = Decimal("0.00")
        current_income = Decimal("0.00")
        category_current = {}
        category_previous = {}

        for transaction in transaction_rows:
            if account_currency.get(transaction.account_id) != currency:
                continue
            amount = Decimal(transaction.amount)
            is_recent = transaction.transaction_date >= recent_start
            if transaction.type == "income" and is_recent:
                current_income += amount
            elif transaction.type == "expense":
                target = category_current if is_recent else category_previous
                category_name = category_names.get(transaction.category_id, "Uncategorized")
                target[category_name] = target.get(category_name, Decimal("0.00")) + amount
                if is_recent:
                    current_expenses += amount
                else:
                    previous_expenses += amount

        if previous_expenses > 0 and current_expenses > previous_expenses * Decimal("1.20"):
            increase = (current_expenses - previous_expenses) / previous_expenses * Decimal("100")
            insights.append({
                "type": "warning",
                "title": f"Expenses increased in {currency}",
                "message": f"Your expenses over the last 30 days were {increase:.1f}% higher than the preceding 30 days.",
                "detail": f"{current_expenses:,.2f} vs {previous_expenses:,.2f} {currency}"
            })

        if current_expenses > current_income:
            insights.append({
                "type": "warning",
                "title": f"Negative cash flow in {currency}",
                "message": "Your recorded expenses exceeded your recorded income over the last 30 days.",
                "detail": f"Income: {current_income:,.2f} {currency} · Expenses: {current_expenses:,.2f} {currency}"
            })

        for category_name, amount in category_current.items():
            previous_amount = category_previous.get(category_name, Decimal("0.00"))
            if previous_amount > 0 and amount > previous_amount * Decimal("1.25"):
                increase = (amount - previous_amount) / previous_amount * Decimal("100")
                insights.append({
                    "type": "info",
                    "title": f"Higher spending on {category_name}",
                    "message": f"Spending in this category increased by {increase:.1f}% compared with the previous 30-day period.",
                    "detail": f"{amount:,.2f} vs {previous_amount:,.2f} {currency}"
                })

    active_budgets = Budget.query.filter(
        Budget.user_id == user_id,
        Budget.start_date <= today,
        Budget.end_date >= today
    ).all()

    for budget in active_budgets:
        category_name = category_names.get(budget.category_id, "Uncategorized")
        budget_transactions = Transaction.query.join(
            Account, Transaction.account_id == Account.id
        ).filter(
            Transaction.user_id == user_id,
            Account.user_id == user_id,
            Account.currency == budget.currency,
            Transaction.category_id == budget.category_id,
            Transaction.type == "expense",
            Transaction.transaction_date >= budget.start_date,
            Transaction.transaction_date <= today
        ).all()
        spent = sum(
            (Decimal(row.amount) for row in budget_transactions),
            Decimal("0.00")
        )
        if budget.amount > 0:
            usage = spent / Decimal(budget.amount) * Decimal("100")
            if usage >= 80:
                insights.append({
                    "type": "danger" if usage >= 100 else "warning",
                    "title": f"{category_name} budget {'exceeded' if usage >= 100 else 'nearly reached'}",
                    "message": f"You have used {usage:.1f}% of this active budget.",
                    "detail": f"{spent:,.2f} / {Decimal(budget.amount):,.2f} {budget.currency} · Ends {budget.end_date}"
                })

    goals = SavingsGoal.query.filter_by(user_id=user_id).all()
    for goal in goals:
        remaining = max(Decimal(goal.target_amount) - Decimal(goal.current_amount), Decimal("0.00"))
        if remaining > 0 and goal.deadline and goal.deadline < today:
            insights.append({
                "type": "warning",
                "title": f"Savings goal overdue: {goal.name}",
                "message": "The target date has passed and the goal is not fully funded.",
                "detail": f"{remaining:,.2f} {goal.currency} remaining"
            })

    priority = {"danger": 0, "warning": 1, "info": 2}
    insights.sort(key=lambda item: priority.get(item["type"], 3))

    return render_template(
        "insights.html",
        insights=insights,
        recent_start=recent_start,
        previous_start=previous_start,
        previous_end=previous_end
    )

@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


if __name__ == "__main__":
    with app.app_context():
        from models import User, Account, Category, Transaction
        from models import Budget, SavingsGoal, Insight, Forecast

        db.create_all()
        print("Moneta database created successfully!")

    app.run(debug=app.config["DEBUG"], port=5001)
