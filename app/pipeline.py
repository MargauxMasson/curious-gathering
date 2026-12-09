"""The gated event pipeline.

A project moves through stages. Each stage runs one or more expert agents (in
parallel), then stops at a human GATE where the organizer approves, asks for
changes, or rejects the project. Nothing moves forward without a decision.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Event formats offered when creating a project.
FORMATS = {
    "science_beer_talk": "Science & Beer talk",
    "women_table_of_8": "Women's meetup (table of 8)",
    "workshop": "Workshop",
    "fun_networking": "Fun networking mixer",
    "entrepreneurs_meetup": "Entrepreneurs meetup",
    "coffee_meetup": "Coffee meetup",
    "food_experience": "Food experience / supper club",
    "other": "Other",
}

# Formats that need a speaker or a workshop host.
NEEDS_SPEAKER = {"science_beer_talk", "workshop", "entrepreneurs_meetup"}


@dataclass
class Task:
    agent: str
    instruction: str
    formats: set[str] | None = None  # None = all formats

    def applies_to(self, fmt: str) -> bool:
        return self.formats is None or fmt in self.formats


@dataclass
class Stage:
    key: str
    title: str
    gate_question: str
    tasks: list[Task] = field(default_factory=list)

    def tasks_for(self, fmt: str) -> list[Task]:
        return [t for t in self.tasks if t.applies_to(fmt)]


STAGES: list[Stage] = [
    Stage(
        key="research",
        title="1. Market research",
        gate_question="Is this concept worth launching? (Go / adjust / no-go)",
        tasks=[
            Task("market_researcher", "Research the landscape in the project's city for this event idea and give a verdict."),
        ],
    ),
    Stage(
        key="concept",
        title="2. Event concept",
        gate_question="Which name, format and price do you choose?",
        tasks=[
            Task("event_designer", "Design the event concept based on the brief and the approved research."),
        ],
    ),
    Stage(
        key="sourcing",
        title="3. Venues, speakers & budget",
        gate_question="Which venue (and speaker/topic) do you pick, and do you approve the budget?",
        tasks=[
            Task("venue_scout", "Shortlist venues in the project's city that fit the approved concept."),
            Task(
                "speaker_scout",
                "Propose topics and where to source speakers or workshop hosts for the approved concept.",
                formats=NEEDS_SPEAKER,
            ),
            Task("budget_planner", "Build the budget, ticket price and break-even for the approved concept."),
        ],
    ),
    Stage(
        key="launch_prep",
        title="4. Admin & marketing",
        gate_question="Is the admin checklist OK and is the copy ready to publish (by you)?",
        tasks=[
            Task("legal_admin", "Prepare the local admin & compliance checklist for this event."),
            Task("marketing_copywriter", "Write the bilingual event page, social posts and promotion calendar."),
        ],
    ),
    Stage(
        key="experience",
        title="5. Guest experience & day-of",
        gate_question="Ready to run the event? Approve to mark the project as ready.",
        tasks=[
            Task("community_manager", "Design the guest experience, day-of checklist, host script and follow-up."),
        ],
    ),
]

STAGE_BY_KEY = {s.key: s for s in STAGES}
