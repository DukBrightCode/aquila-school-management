"""
apps/academics/results.py : REPLACES your current file.

Changes from your version:
  * Full Term now carries the Mid Term marks into the total (30 + 70 = 100).
    Set FULL_TERM_INCLUDES_MID_TERM = False in settings.py to turn that off.
  * report_components / out_of_for / compute_subject_result use that rule.
  * New: report_columns (the columns of the full-term report), class_stats
    (sub positions, class max/min/avg, totals for the whole class).
Everything else is as before, and the Mid Term results are unchanged.
"""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings

from apps.academics.models import AssessmentType, ClassSubjectTeacher, GradingScale, Score
from apps.academics.streams import allowed_subject_ids_by_student

TWO_PLACES = Decimal("0.01")


def _includes_mid_term(exam_type):
    return (
        exam_type == Score.ExamType.FULL_TERM
        and getattr(settings, "FULL_TERM_INCLUDES_MID_TERM", True)
    )


def components_for(term, exam_type):
    """Active assessment components that belong to this exam type for the term."""
    return AssessmentType.objects.filter(
        term=term, is_active=True, exam_type=exam_type
    ).order_by("id")


def report_components(term, exam_type):
    """Components that make up a report: for Full Term, the Mid Term ones come first."""
    comps = list(components_for(term, exam_type))
    if _includes_mid_term(exam_type):
        comps = list(components_for(term, Score.ExamType.MID_TERM)) + comps
    return comps


def out_of_for(term, exam_type):
    return sum((c.weight_percentage for c in report_components(term, exam_type)), Decimal("0"))


def grade_for(total, exam_type):
    # Highest grade whose minimum the total reaches: tolerant of gaps/overlaps.
    return (
        GradingScale.objects.filter(exam_type=exam_type, min_score__lte=total)
        .order_by("-min_score")
        .first()
    )


def compute_subject_result(student, subject, term, exam_type=Score.ExamType.FULL_TERM):
    """
    Returns {total_score, out_of, has_scores, parts[], grade_letter, remark}.
    Each part's contribution = raw / max_score * weight.
    """
    comps = report_components(term, exam_type)
    scores = {
        s.assessment_type_id: s.score_value
        for s in Score.objects.filter(
            student=student, subject=subject, term=term, assessment_type__in=comps
        )
    }

    total = Decimal("0")
    out_of = Decimal("0")
    parts = []
    for at in comps:
        out_of += at.weight_percentage
        raw = scores.get(at.id)
        earned = Decimal("0")
        if raw is not None:
            earned = Decimal(raw) / at.max_score * at.weight_percentage
        total += earned
        parts.append({
            "id": at.id,
            "name": at.name,
            "raw": raw,
            "max": at.max_score,
            "weight": at.weight_percentage,
            "earned": earned.quantize(TWO_PLACES, rounding=ROUND_HALF_UP),
        })

    total = total.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
    grade = grade_for(total, exam_type) if scores else None
    return {
        "total_score": total,
        "out_of": out_of,
        "has_scores": bool(scores),
        "parts": parts,
        "grade_letter": grade.grade_letter if grade else "-",
        "remark": grade.remark if grade else "-",
    }


def report_columns(term, exam_type=Score.ExamType.FULL_TERM):
    """
    The score columns of the full-term report, built from the admin's Assessment types:
      CA        = the mid-term components whose name contains "CA" (1st CA + 2nd CA)
      Mid-Term  = the other mid-term components (the mid-term exam)
      then one column for each full-term component (Project, Note, Assignment, ...).
    Each column: {"label", "weight", "ids"}.
    """
    columns = []
    if _includes_mid_term(exam_type):
        mid = list(components_for(term, Score.ExamType.MID_TERM))
        ca = [c for c in mid if "CA" in c.name.upper()]
        rest = [c for c in mid if c not in ca]
        if ca:
            columns.append({"label": "CA", "components": ca})
        if rest:
            columns.append({"label": "Mid-Term", "components": rest})
    for c in components_for(term, exam_type):
        columns.append({"label": c.name, "components": [c]})
    for col in columns:
        col["weight"] = sum((c.weight_percentage for c in col["components"]), Decimal("0"))
        col["ids"] = {c.id for c in col["components"]}
    return columns


def class_stats(arm, term, exam_type):
    """
    Whole-class figures for one arm, each student judged only on the subjects they take.
    Returns {
      "subjects": {subject_id: {"max", "min", "avg", "positions": {student_id: position}}},
      "student_totals": {student_id: sum of that student's subject totals},
    }
    """
    allowed = allowed_subject_ids_by_student(arm)
    comps = report_components(term, exam_type)
    comp_by_id = {c.id: c for c in comps}

    rows = Score.objects.filter(
        student_id__in=allowed.keys(), term=term, assessment_type__in=comps
    ).values_list("student_id", "subject_id", "assessment_type_id", "score_value")

    marks = defaultdict(lambda: defaultdict(Decimal))        # subject -> student -> marks
    for sid, subject_id, at_id, value in rows:
        if subject_id not in allowed[sid]:
            continue
        comp = comp_by_id[at_id]
        marks[subject_id][sid] += Decimal(value) / comp.max_score * comp.weight_percentage

    subjects = {}
    student_totals = defaultdict(Decimal)
    for subject_id, per_student in marks.items():
        values = {sid: m.quantize(TWO_PLACES, rounding=ROUND_HALF_UP) for sid, m in per_student.items()}
        listed = list(values.values())
        subjects[subject_id] = {
            "max": max(listed),
            "min": min(listed),
            "avg": (sum(listed) / len(listed)).quantize(TWO_PLACES, rounding=ROUND_HALF_UP),
            "positions": {sid: 1 + sum(1 for other in listed if other > v) for sid, v in values.items()},
        }
        for sid, v in values.items():
            student_totals[sid] += v

    return {"subjects": subjects, "student_totals": dict(student_totals)}


def _teacher_label(teacher):
    user = getattr(teacher, "user", teacher)
    return user.get_full_name() or user.username


def subject_teacher_name(arm, subject):
    """Name of the teacher for this subject in this arm ('' if unknown)."""
    if arm is None:
        return ""

    assignment = (
        ClassSubjectTeacher.objects.filter(class_arm=arm, subject=subject)
        .select_related("teacher__user")
        .first()
    )
    if assignment and assignment.display_name:
        return assignment.display_name

    # Fallback: the timetable, if it records a teacher for this class and subject.
    try:
        from apps.timetable.models import TimetableSlot
        slot = (
            TimetableSlot.objects.filter(
                class_arm=arm, subject=subject, teacher__isnull=False
            )
            .select_related("teacher__user")
            .first()
        )
        if slot:
            return _teacher_label(slot.teacher)
    except Exception:
        pass
    return ""


def ordinal(n):
    """1 -> 1st, 2 -> 2nd, 3 -> 3rd, 11 -> 11th, 22 -> 22nd ..."""
    if 10 <= n % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def class_positions(arm, term, exam_type):
    """
    Returns ({student_id: "3rd"}, class_size) for one class arm, computed once for the whole class.
    Each student is ranked by overall average over the subjects THEY take
    (their stream's subjects plus any electives they were given).
    """
    allowed = allowed_subject_ids_by_student(arm)          # {student_id: {subject ids}}
    total_students = len(allowed)

    comps = report_components(term, exam_type)
    comp_by_id = {c.id: c for c in comps}

    scores = Score.objects.filter(
        student_id__in=allowed.keys(), term=term, assessment_type__in=comps
    )

    totals = defaultdict(lambda: defaultdict(Decimal))      # student -> subject -> marks
    for sid, subject_id, at_id, value in scores.values_list(
        "student_id", "subject_id", "assessment_type_id", "score_value"
    ):
        if subject_id not in allowed[sid]:
            continue                                         # a subject this student doesn't take
        comp = comp_by_id[at_id]
        totals[sid][subject_id] += Decimal(value) / comp.max_score * comp.weight_percentage

    averages = {}
    for sid, per_subject in totals.items():
        if per_subject:
            average = sum(per_subject.values()) / len(per_subject)
            averages[sid] = average.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)

    positions = {
        sid: ordinal(1 + sum(1 for other in averages.values() if other > avg))
        for sid, avg in averages.items()
    }
    return positions, total_students


def class_position_info(student, term, exam_type):
    """Returns (position_text, total_students) for the student's class arm."""
    arm = student.current_class_arm
    if arm is None:
        return "N/A", 0
    positions, total_students = class_positions(arm, term, exam_type)
    return positions.get(student.id, "N/A"), total_students