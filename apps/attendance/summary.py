"""
Term attendance for the report card. apps/attendance/summary.py

Typed figures win (the class teacher types Present per student, and Times Opened once per class).
Otherwise the figures are counted from the daily attendance marked inside the term's dates.
Late counts as present. Anything unknown stays None (the report shows a dash).
"""
from decimal import Decimal, ROUND_HALF_UP

from .models import AttendanceRecord, ClassTermAttendance, DailyAttendance, StudentTermAttendance

PRESENT_STATUSES = ("PRESENT", "LATE")


def term_attendance(student, term):
    arm = student.current_class_arm
    opened = present = None

    if arm is not None:
        opened = (
            ClassTermAttendance.objects.filter(class_arm=arm, term=term)
            .values_list("times_opened", flat=True).first()
        )
    present = (
        StudentTermAttendance.objects.filter(student=student, term=term)
        .values_list("times_present", flat=True).first()
    )

    if arm is not None and term.start_date and term.end_date and (opened is None or present is None):
        days = DailyAttendance.objects.filter(class_arm=arm, date__range=(term.start_date, term.end_date))
        marked_days = days.count()
        if marked_days:
            if opened is None:
                opened = marked_days
            if present is None:
                present = AttendanceRecord.objects.filter(
                    daily_attendance__in=days, student=student, status__in=PRESENT_STATUSES
                ).count()

    absent = rate = None
    if opened is not None and present is not None:
        absent = max(opened - present, 0)
        if opened:
            rate = (Decimal(present) * 100 / Decimal(opened)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
            rate = min(rate, Decimal("100.0"))

    return {"opened": opened, "present": present, "absent": absent, "rate": rate}