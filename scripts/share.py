"""Bundle the AI onboarding guide and project using an explicit public file list."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile


PROJECT = Path(__file__).resolve().parents[1]
HANDBOOK = ("templates/onboarding.md", "COACH.md", "COACHING_METHOD.md", "templates/athlete.md")
PUBLIC_FILES = (
    *HANDBOOK, "training-courses.json", "AGENTS.md", "AI_HANDOFF.md", "README.md",
    "READONLY_AGENT.md", "requirements-agent.txt",
    "start-coach.cmd", "start-readonly-coach.cmd", "open-dashboard.cmd",
    ".gitignore", "requirements.txt", "garmin_export.py",
    "scripts/enable-sync.ps1", "scripts/ollama-coach.py", "scripts/readonly_coach.py", "scripts/share.py",
    "coach/__init__.py", "coach/dates.py", "coach/graph.py", "coach/model.py", "coach/planner.py",
    "coach/prompts.py", "coach/rag.py", "coach/reader.py", "coach/registry.py", "coach/state.py",
    "coach/weather.py", "coach/workflow.py",
    "training/__init__.py", "training/__main__.py", "training/assessment.py",
    "training/fit.py", "training/guidance.py", "training/plan_image.py",
    "training/plan_preview.py", "training/plans.py", "training/publish.py",
    "training/records.py", "training/sessions.py", "training/store.py", "training/workout_dsl.py",
    "training/ui/app.css", "training/ui/app.js", "training/ui/index.html", "training/ui/plan-preview.js",
    "tests/test_garmin_export.py", "tests/test_plans.py", "tests/test_training.py",
    "tests/test_readonly_coach.py", "tests/test_coach_refactor.py", "tests/test_coach_graph.py",
    "tests/test_coach_weather.py", "tests/test_coach_rag.py",
)


def handbook():
    sections = [(PROJECT / name).read_text(encoding="utf-8").strip() for name in HANDBOOK]
    sections.append("# 通用课程库")
    for course in json.loads((PROJECT / "training-courses.json").read_text(encoding="utf-8")):
        sections.append(f"## {course['name']}\n\n{course['content']}")
        if course["id"] != "rest":
            sections.append(f"```text\n{course['workout_dsl']}\n```")
    return "\n\n".join(sections) + "\n"


def main():
    output = PROJECT / "dist"
    output.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=output) as temp:
        bundle = Path(temp) / "running-coach.zip"
        with ZipFile(bundle, "w", compression=ZIP_DEFLATED) as archive:
            archive.writestr("START_HERE.md", handbook())
            for name in PUBLIC_FILES:
                path = PROJECT / name
                if path.resolve() != path:
                    raise ValueError(f"Unexpected link in share list: {name}")
                archive.write(path, name)
        print(bundle.replace(output / bundle.name))


if __name__ == "__main__":
    main()
