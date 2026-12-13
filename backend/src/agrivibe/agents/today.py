"""Today's date, for the agents that answer the farmer: the orchestrator and the Advisory Agent.

A model does not know the date. Without it, AgriVibe advised work and quoted deadlines that had already passed.
"""

from datetime import datetime, timedelta, timezone

from langchain.agents.middleware import ModelRequest, dynamic_prompt

# A fixed offset, not ZoneInfo: Sri Lanka has no daylight saving, and Windows has no time zone database.
SRI_LANKA = timezone(timedelta(hours=5, minutes=30))


@dynamic_prompt
def todays_date(request: ModelRequest) -> str:
    """Adds today's date in Sri Lanka to the system prompt.

    This runs before every model call, because the agents are built once and the server then runs for weeks.
    """
    now = datetime.now(SRI_LANKA)
    return (
        f"{request.system_prompt or ''}\n\n"
        f"Today is {now:%A} {now.day} {now:%B %Y}. Compare it with the dates in the evidence. If a date or a deadline "
        "has passed, say so plainly, and never advise the work or the claim as if it were still to come."
    )
