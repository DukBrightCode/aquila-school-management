from datetime import date

from django.test import TestCase, override_settings

from apps.academics.models import (
    AssessmentType, GradingScale, HeadOfSchool, Score, Skill, StudentSkillRating,
)
from apps.academics.results import class_positions, class_stats, compute_subject_result, report_columns
from apps.academics.services.result_mailer import build_report_card_context, report_template_for
from apps.attendance.models import (
    AttendanceRecord, ClassTermAttendance, DailyAttendance, StudentTermAttendance,
)
from apps.attendance.summary import term_attendance
from apps.school_structure.models import AcademicSession, ClassArm, ClassLevel, Subject, Term
from apps.students.models import Student


class FullTermTests(TestCase):
    def setUp(self):
        level = ClassLevel.objects.create(name="JSS1", category="JSS", order=1)
        self.arm = ClassArm.objects.create(class_level=level, name="A")
        session = AcademicSession.objects.create(name="2026/2027")
        self.term = Term.objects.create(
            session=session, name="FIRST", is_current=True,
            start_date=date(2026, 9, 14), end_date=date(2026, 12, 18),
            next_term_begins=date(2027, 1, 11),
        )

        def comp(name, mx, exam_type):
            return AssessmentType.objects.create(
                term=self.term, name=name, max_score=mx, weight_percentage=mx, exam_type=exam_type)

        self.ca1 = comp("1st CA", 5, "MID_TERM")
        self.ca2 = comp("2nd CA", 5, "MID_TERM")
        self.mid_exam = comp("EXAM", 20, "MID_TERM")
        self.project = comp("Project", 10, "FULL_TERM")
        self.exam = comp("Exam", 50, "FULL_TERM")

        GradingScale.objects.create(min_score=0, max_score=49, grade_letter="F", remark="Fail", exam_type="FULL_TERM")
        GradingScale.objects.create(min_score=50, max_score=100, grade_letter="P", remark="Pass", exam_type="FULL_TERM")

        self.maths = Subject.objects.create(name="Mathematics", code="MTH")

        def student(first):
            return Student.objects.create(
                first_name=first, last_name="X", gender="M", current_class_level=level,
                current_class_arm=self.arm, date_enrolled="2026-09-01")

        self.a = student("Ada")
        self.b = student("Ben")

        def score(student, comp, value):
            Score.objects.create(
                student=student, subject=self.maths, class_arm=self.arm, term=self.term,
                assessment_type=comp, exam_type=comp.exam_type, score_value=value)

        # Ada: mid-term 30, full-term 60 -> 90.  Ben: mid-term 18, full-term 35 -> 53.
        for c, v in ((self.ca1, 5), (self.ca2, 5), (self.mid_exam, 20), (self.project, 10), (self.exam, 50)):
            score(self.a, c, v)
        for c, v in ((self.ca1, 4), (self.ca2, 4), (self.mid_exam, 10), (self.project, 5), (self.exam, 30)):
            score(self.b, c, v)

    # ---- the maths
    def test_full_term_total_carries_the_mid_term_marks(self):
        res = compute_subject_result(self.a, self.maths, self.term, "FULL_TERM")
        self.assertEqual(res["total_score"], 90)
        self.assertEqual(res["out_of"], 90)

    def test_mid_term_total_is_unchanged(self):
        res = compute_subject_result(self.a, self.maths, self.term, "MID_TERM")
        self.assertEqual(res["total_score"], 30)
        self.assertEqual(res["out_of"], 30)

    @override_settings(FULL_TERM_INCLUDES_MID_TERM=False)
    def test_carry_over_can_be_switched_off(self):
        res = compute_subject_result(self.a, self.maths, self.term, "FULL_TERM")
        self.assertEqual(res["total_score"], 60)
        self.assertEqual([c["label"] for c in report_columns(self.term, "FULL_TERM")], ["Project", "Exam"])

    def test_columns_follow_the_assessment_types(self):
        cols = report_columns(self.term, "FULL_TERM")
        self.assertEqual([c["label"] for c in cols], ["CA", "Mid-Term", "Project", "Exam"])
        self.assertEqual([c["weight"] for c in cols], [10, 20, 10, 50])

    def test_class_statistics_and_sub_positions(self):
        stats = class_stats(self.arm, self.term, "FULL_TERM")
        maths = stats["subjects"][self.maths.id]
        self.assertEqual((maths["max"], maths["min"]), (90, 53))
        self.assertEqual(float(maths["avg"]), 71.5)
        self.assertEqual(maths["positions"][self.a.id], 1)
        self.assertEqual(maths["positions"][self.b.id], 2)
        self.assertEqual(stats["student_totals"][self.a.id], 90)

    # ---- the report data
    def test_full_term_context(self):
        ctx = build_report_card_context(self.a.id, self.term.id, exam_type="FULL_TERM")
        row = ctx["results_table"][0]
        self.assertEqual(row["cells"], [10, 20, 10, 50])
        self.assertEqual((row["class_max"], row["class_min"]), (90, 53))
        self.assertEqual(row["sub_position"], 1)
        self.assertEqual(ctx["total_obtained"], 90)
        self.assertEqual(ctx["total_obtainable"], 90)
        self.assertEqual((ctx["highest_in_class"], ctx["lowest_in_class"]), (90, 53))
        self.assertEqual(ctx["overall_grade"], "P")
        self.assertEqual(ctx["resumption_date"], date(2027, 1, 11))
        self.assertEqual(len(ctx["columns"]), 4)

    def test_switching_class_position_off_keeps_the_sub_positions(self):
        self.arm.show_position = False
        self.arm.save()
        ctx = build_report_card_context(self.a.id, self.term.id, exam_type="FULL_TERM")
        row = ctx["results_table"][0]
        self.assertIsNone(ctx["position"])                # the overall class position is hidden
        self.assertEqual(row["sub_position"], 1)          # each subject's position stays
        self.assertEqual(row["class_max"], 90)            # and so do the class figures

    def test_mid_term_context_has_no_full_term_extras(self):
        ctx = build_report_card_context(self.a.id, self.term.id, exam_type="MID_TERM")
        self.assertNotIn("columns", ctx)
        self.assertEqual(ctx["results_table"][0]["total_score"], 30)

    def test_each_exam_type_picks_its_own_template(self):
        self.assertEqual(report_template_for("FULL_TERM"), "academics/report_card_full.html")
        self.assertEqual(report_template_for("MID_TERM"), "academics/report_card.html")

    # ---- skills and head of school
    def test_skills_are_split_into_affective_and_psychomotor(self):
        punctuality = Skill.objects.create(name="Punctuality")                      # affective by default
        Skill.objects.create(name="Handwriting", category="PSYCHOMOTOR")
        StudentSkillRating.objects.create(student=self.a, term=self.term, skill=punctuality, rating=5)
        ctx = build_report_card_context(self.a.id, self.term.id, exam_type="FULL_TERM")
        self.assertEqual(ctx["affective"], [{"name": "Punctuality", "rating": 5}])
        self.assertEqual(ctx["psychomotor"], [{"name": "Handwriting", "rating": None}])

    def test_only_one_head_of_school_is_current(self):
        first = HeadOfSchool.objects.create(name="Dr First")
        second = HeadOfSchool.objects.create(name="Dr Second")
        first.refresh_from_db()
        self.assertFalse(first.is_current)
        ctx = build_report_card_context(self.a.id, self.term.id, exam_type="FULL_TERM")
        self.assertEqual(ctx["head_of_school"], second)

    # ---- the new design and the class cache
    @staticmethod
    def squash(text):
        """Whitespace-insensitive comparison: a code formatter may move line breaks inside the template."""
        import re
        return re.sub(r"\s+", "", text)

    def render_page(self):
        from django.template.loader import render_to_string
        ctx = build_report_card_context(self.a.id, self.term.id, logo_url="/static/logo.jpg", exam_type="FULL_TERM")
        return self.squash(render_to_string("academics/_report_page_full.html", ctx))

    def test_new_design_renders_with_the_report_data(self):
        html = self.render_page()
        for text in ("TERMINAL REPORT", "Mathematics", "Sub<br>Position", "Class Position:", "11-01-2027"):
            self.assertIn(self.squash(text), html)

    def test_new_design_hides_only_the_class_position_when_switched_off(self):
        self.arm.show_position = False
        self.arm.save()
        html = self.render_page()
        self.assertNotIn(self.squash("Class Position:"), html)    # the overall position pill goes
        self.assertIn(self.squash("Sub<br>Position"), html)       # the sub-position column stays
        self.assertIn(self.squash("Class<br>MAX"), html)          # and so do the class figures

    def test_class_positions(self):
        positions, total = class_positions(self.arm, self.term, "FULL_TERM")
        self.assertEqual((positions[self.a.id], positions[self.b.id], total), ("1st", "2nd", 2))

    def test_class_figures_are_computed_once_for_a_whole_class(self):
        cache = {}
        build_report_card_context(self.a.id, self.term.id, exam_type="FULL_TERM", cache=cache)
        build_report_card_context(self.b.id, self.term.id, exam_type="FULL_TERM", cache=cache)
        self.assertEqual(len(cache), 2)                    # one entry for the stats, one for the positions


class AttendanceTests(TestCase):
    def setUp(self):
        level = ClassLevel.objects.create(name="JSS1", category="JSS", order=1)
        self.arm = ClassArm.objects.create(class_level=level, name="A")
        session = AcademicSession.objects.create(name="2026/2027")
        self.term = Term.objects.create(
            session=session, name="FIRST", is_current=True,
            start_date=date(2026, 9, 14), end_date=date(2026, 12, 18))
        self.student = Student.objects.create(
            first_name="Ada", last_name="X", gender="F", current_class_level=level,
            current_class_arm=self.arm, date_enrolled="2026-09-01")

    def mark(self, day, status, when=None):
        daily, _ = DailyAttendance.objects.get_or_create(class_arm=self.arm, date=date(2026, 9, day))
        AttendanceRecord.objects.create(daily_attendance=daily, student=self.student, status=status)

    def test_nothing_marked_or_typed_gives_nothing(self):
        result = term_attendance(self.student, self.term)
        self.assertEqual(result, {"opened": None, "present": None, "absent": None, "rate": None})

    def test_counted_from_daily_marks_with_late_as_present(self):
        for day, status in ((14, "PRESENT"), (15, "PRESENT"), (16, "LATE"), (17, "ABSENT")):
            self.mark(day, status)
        result = term_attendance(self.student, self.term)
        self.assertEqual((result["opened"], result["present"], result["absent"]), (4, 3, 1))
        self.assertEqual(float(result["rate"]), 75.0)

    def test_typed_figures_win(self):
        self.mark(14, "PRESENT")
        ClassTermAttendance.objects.create(class_arm=self.arm, term=self.term, times_opened=100)
        StudentTermAttendance.objects.create(student=self.student, term=self.term, times_present=90)
        result = term_attendance(self.student, self.term)
        self.assertEqual((result["opened"], result["present"], result["absent"]), (100, 90, 10))
        self.assertEqual(float(result["rate"]), 90.0)

    def test_typed_present_with_opened_counted_from_the_daily_marks(self):
        for day in (14, 15, 16, 17):
            self.mark(day, "PRESENT")
        StudentTermAttendance.objects.create(student=self.student, term=self.term, times_present=2)
        result = term_attendance(self.student, self.term)
        self.assertEqual((result["opened"], result["present"]), (4, 2))

    def test_days_outside_the_term_dates_are_ignored(self):
        daily = DailyAttendance.objects.create(class_arm=self.arm, date=date(2027, 2, 1))
        AttendanceRecord.objects.create(daily_attendance=daily, student=self.student, status="PRESENT")
        self.assertIsNone(term_attendance(self.student, self.term)["opened"])