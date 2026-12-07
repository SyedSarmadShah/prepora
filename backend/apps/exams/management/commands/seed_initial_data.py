"""Idempotent seed: categories, topics, sample plans and default exam configurations.

Safe to run repeatedly. Nothing is overwritten once it exists, so admin edits are preserved.
Prices are SAMPLE values; change them in the admin panel.
"""
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils.text import slugify

from apps.billing.models import SubscriptionPlan
from apps.exams.models import ExamConfiguration, ExamSectionConfig
from apps.questions.models import Category, Topic

CATEGORIES = {
    "verbal": ("Verbal Intelligence", 1, 84, [
        "Synonyms", "Antonyms", "Analogies", "Sentence Completion", "Word Relationships",
        "Coding and Decoding", "Verbal Reasoning"]),
    "non-verbal": ("Non-Verbal Intelligence", 2, 64, [
        "Shape Patterns", "Figure Sequences", "Missing Figures", "Spatial Reasoning", "Rotations", "Matrices"]),
    "academic": ("Academic Test", 3, 50, [
        "English", "Mathematics", "Physics", "Chemistry", "General Knowledge"]),
}
SECTION_SECONDS = 30 * 60
PRACTICE_QUESTIONS = 20

PLANS = [
    ("Monthly", "monthly", Decimal("1500"), 30, 1),
    ("Quarterly", "quarterly", Decimal("3500"), 90, 2),
    ("Six Months", "six-months", Decimal("6000"), 180, 3),
]


class Command(BaseCommand):
    help = "Seed categories, topics, sample subscription plans and default exam configurations."

    @transaction.atomic
    def handle(self, *args, **options):
        cats = {}
        for slug, (name, order, _count, topics) in CATEGORIES.items():
            cat, _ = Category.objects.get_or_create(slug=slug, defaults={"name": name, "sort_order": order})
            cats[slug] = cat
            for t in topics:
                Topic.objects.get_or_create(category=cat, slug=slugify(t), defaults={"name": t})

        for name, slug, price, days, order in PLANS:
            SubscriptionPlan.objects.get_or_create(
                slug=slug, defaults={"name": name, "price": price, "duration_days": days, "sort_order": order}
            )

        order = 0
        for slug, (name, _o, count, _t) in CATEGORIES.items():
            order += 1
            cfg, created = ExamConfiguration.objects.get_or_create(
                slug=f"{slug}-section-test",
                defaults={"name": f"{name} - Timed Test", "mode": ExamConfiguration.Mode.SECTION, "sort_order": order},
            )
            if created:
                ExamSectionConfig.objects.create(
                    configuration=cfg, category=cats[slug], order=1, question_count=count, duration_seconds=SECTION_SECONDS
                )

        mock, created = ExamConfiguration.objects.get_or_create(
            slug="full-mock-test",
            defaults={"name": "Full Mock Test", "mode": ExamConfiguration.Mode.FULL_MOCK, "sort_order": 10,
                      "description": "Verbal, Non-Verbal and Academic sections, each with its own 30-minute timer."},
        )
        if created:
            for i, slug in enumerate(CATEGORIES, start=1):
                ExamSectionConfig.objects.create(
                    configuration=mock, category=cats[slug], order=i,
                    question_count=CATEGORIES[slug][2], duration_seconds=SECTION_SECONDS,
                )

        for i, (slug, (name, _o, _c, _t)) in enumerate(CATEGORIES.items(), start=20):
            cfg, created = ExamConfiguration.objects.get_or_create(
                slug=f"{slug}-practice",
                defaults={"name": f"{name} - Practice", "mode": ExamConfiguration.Mode.PRACTICE, "sort_order": i,
                          "shuffle_options": False,
                          "answer_reveal_policy": ExamConfiguration.RevealPolicy.IMMEDIATE},
            )
            if created:
                ExamSectionConfig.objects.create(
                    configuration=cfg, category=cats[slug], order=1, question_count=PRACTICE_QUESTIONS, duration_seconds=0
                )

        self.stdout.write(self.style.SUCCESS("Seed data ready."))
