"""
Default stages. The thesis stages are the catalog's (the Administrator approves the title,
the draft and the final copy). The dissertation stages are a starting point the school has
not confirmed: edit them under Staff screens > Stages.
"""

from django.db import migrations

STAGES = [
    # kind, order, name, days before the final due date, asks for title, needs a file, instructions
    ("thesis", 1, "Title approval", 150, True, False,
     "Propose your thesis title, with a paragraph on what you will study, in the note box. "
     "A one-page proposal file is welcome but not required."),
    ("thesis", 2, "Draft approval", 60, False, True,
     "Upload your complete draft. The Administrator will approve it or return it with comments."),
    ("thesis", 3, "Final approval", 0, False, True,
     "Upload the final copy, with every correction made. Due February 1."),
    ("dissertation", 1, "Topic approval", 365, True, False,
     "Propose your dissertation title and the ministry problem it addresses, in the note box."),
    ("dissertation", 2, "Proposal approval", 270, False, True,
     "Upload your proposal: the problem, why it matters, how you will study it, and an outline of the chapters."),
    ("dissertation", 3, "Draft approval", 90, False, True,
     "Upload your complete draft. The Administrator will approve it or return it with comments."),
    ("dissertation", 4, "Final approval", 0, False, True,
     "Upload the final copy, with every correction made. Due February 1."),
]


def add_stages(apps, schema_editor):
    Stage = apps.get_model("theses", "Stage")
    for kind, order, name, days, title, needs_file, instructions in STAGES:
        Stage.objects.get_or_create(kind=kind, order=order, defaults={
            "name": name, "days_before_due": days, "asks_for_title": title, "needs_file": needs_file,
            "instructions": instructions,
        })


class Migration(migrations.Migration):
    dependencies = [("theses", "0001_initial")]
    operations = [migrations.RunPython(add_stages, migrations.RunPython.noop)]
