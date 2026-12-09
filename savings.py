from models import SavingsGoal, GoalContribution
from extensions import db


def create_savings_goal(
    user_id,
    name,
    target_amount,
    currency,
    deadline
):
    new_goal = SavingsGoal(
        user_id=user_id,
        name=name,
        target_amount=target_amount,
        currency=currency,
        current_amount=0,
        deadline=deadline
    )

    db.session.add(new_goal)
    db.session.commit()

    return new_goal


def add_contribution(
    goal,
    amount,
    contribution_date
):
    contribution = GoalContribution(
        goal_id=goal.id,
        amount=amount,
        contribution_date=contribution_date
    )

    goal.current_amount += amount

    db.session.add(contribution)
    db.session.commit()

    return contribution