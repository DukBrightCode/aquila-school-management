from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.attendance.models import (
    AttendanceRecord, ClassTermAttendance, DailyAttendance, StudentTermAttendance,
)
from apps.attendance.summary import term_attendance
from apps.school_structure.models import AcademicSession, ClassArm, ClassLevel, Term
from apps.staff.models import Teacher
from apps.students.models import Student

User = get_user_model()


class TermAttendancePageTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("admin1", password="x", role="ADMIN")
        lead_u = User.objects.create_user("lead", password="x", role="TEACHER")
        other_u = User.objects.create_user("other", password="x", role="TEACHER")
        self.lead = Teacher.objects.create(user=lead_u, staff_id="T1", date_employed="2020-01-01")
        self.other = Teacher.objects.create(user=other_u, staff_id="T2", date_employed="2020-01-01")

        level = ClassLevel.objects.create(name="JSS1", category="JSS", order=1)
        self.arm = ClassArm.objects.create(class_level=level, name="A")
        self.arm.class_teachers.add(self.lead)
        session = AcademicSession.objects.create(name="2026/2027")
        self.term = Term.objects.create(
            session=session, name="FIRST", is_current=True,
            start_date=date(2026, 9, 14), end_date=date(2026, 12, 18))

        def student(first):
            return Student.objects.create(
                first_name=first, last_name="X", gender="F", current_class_level=level,
                current_class_arm=self.arm, date_enrolled="2026-09-01")

        self.s1, self.s2 = student("Ada"), student("Ben")
        self.url = reverse("academics:class_term_attendance")

    def post(self, data):
        payload = {"arm": self.arm.id, "term": self.term.id}
        payload.update(data)
        return self.client.post(self.url, payload)

    def test_class_teacher_saves_times_opened_and_present(self):
        self.client.login(username="lead", password="x")
        self.post({"times_opened": "90", f"p_{self.s1.id}": "80", f"p_{self.s2.id}": "75"})
        self.assertEqual(ClassTermAttendance.objects.get().times_opened, 90)
        result = term_attendance(self.s1, self.term)
        self.assertEqual((result["opened"], result["present"], result["absent"]), (90, 80, 10))
        self.assertEqual(float(result["rate"]), 88.9)

    def test_another_classes_teacher_cannot_save(self):
        self.client.login(username="other", password="x")
        self.post({"times_opened": "90", f"p_{self.s1.id}": "80"})
        self.assertFalse(ClassTermAttendance.objects.exists())
        self.assertFalse(StudentTermAttendance.objects.exists())

    def test_admin_can_save_for_any_class(self):
        self.client.login(username="admin1", password="x")
        self.post({"times_opened": "100", f"p_{self.s1.id}": "99"})
        self.assertEqual(StudentTermAttendance.objects.get().times_present, 99)

    def test_present_more_than_opened_is_rejected_and_nothing_is_saved(self):
        self.client.login(username="lead", password="x")
        self.post({"times_opened": "50", f"p_{self.s1.id}": "60"})
        self.assertFalse(ClassTermAttendance.objects.exists())
        self.assertFalse(StudentTermAttendance.objects.exists())

    def test_text_is_rejected(self):
        self.client.login(username="lead", password="x")
        self.post({"times_opened": "ninety", f"p_{self.s1.id}": "many"})
        self.assertFalse(ClassTermAttendance.objects.exists())
        self.assertFalse(StudentTermAttendance.objects.exists())

    def test_blank_present_goes_back_to_the_daily_marks(self):
        for day in (14, 15, 16):
            daily = DailyAttendance.objects.create(class_arm=self.arm, date=date(2026, 9, day))
            AttendanceRecord.objects.create(daily_attendance=daily, student=self.s1, status="PRESENT")
        self.client.login(username="lead", password="x")
        self.post({f"p_{self.s1.id}": "2"})
        self.assertEqual(term_attendance(self.s1, self.term)["present"], 2)       # typed wins
        self.post({f"p_{self.s1.id}": ""})                                        # cleared
        self.assertFalse(StudentTermAttendance.objects.exists())
        self.assertEqual(term_attendance(self.s1, self.term)["present"], 3)       # daily marks again

    def test_a_student_not_on_the_page_is_left_alone(self):
        StudentTermAttendance.objects.create(student=self.s2, term=self.term, times_present=70)
        self.client.login(username="lead", password="x")
        self.post({f"p_{self.s1.id}": "80"})                                      # s2's field not sent
        self.assertEqual(StudentTermAttendance.objects.get(student=self.s2).times_present, 70)

    def test_present_is_checked_against_the_daily_count_when_opened_is_left_blank(self):
        for day in (14, 15):
            DailyAttendance.objects.create(class_arm=self.arm, date=date(2026, 9, day))   # 2 days marked
        self.client.login(username="lead", password="x")
        self.post({"times_opened": "", f"p_{self.s1.id}": "5"})                   # 5 > the 2 marked days
        self.assertFalse(StudentTermAttendance.objects.exists())