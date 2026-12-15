"""
apps/academics/services/result_mailer.py : REPLACES your current file.
Only build_report_card_context changed (and a small helper was added).
send_result_email is exactly as you had it.
"""
from decimal import Decimal, ROUND_HALF_UP
import logging
from email.mime.image import MIMEImage
from pathlib import Path

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.contrib.staticfiles import finders


from apps.students.models import Student
from apps.school_structure.models import Term, Subject
from apps.academics.models import Score, StudentSkillRating, GradingScale, Skill, HeadOfSchool
from apps.academics.streams import subjects_for_student
from apps.attendance.summary import term_attendance


from apps.academics.services.grade_calculator import calculate_term_result
from utils.pdf_generator import render_html_to_pdf


from apps.academics.results import (
    class_positions,
    class_stats,
    compute_subject_result,
    grade_for,
    out_of_for,
    report_columns,
    subject_teacher_name,
)

logger = logging.getLogger(__name__)

FULL_TERM_TEMPLATE = "academics/report_card_full.html"
MID_TERM_TEMPLATE = "academics/report_card.html"


def report_template_for(exam_type):
    """Mid Term keeps the original design; Full Term uses the terminal-report design."""
    return FULL_TERM_TEMPLATE if exam_type == "FULL_TERM" else MID_TERM_TEMPLATE


def build_report_card_context(student, term, *, logo_cid=None, logo_url=None, report_type='full', exam_type='FULL_TERM', cache=None) -> dict:
    """
    Builds the standardized context dictionary required for rendering student report cards.
    Accepts student and term as model instances or primary key integers.
    exam_type can be 'MID_TERM' or 'FULL_TERM'. Full Term adds the extra figures
    the terminal-report design needs (columns, positions, class statistics, attendance...).
    Pass the same `cache` dict when building a whole class so class figures are computed once.
    """
    cache = {} if cache is None else cache
    if isinstance(student, int):
        student = Student.objects.select_related("current_class_arm").get(pk=student)

    if isinstance(term, int):
        term = Term.objects.select_related("session").get(pk=term)

    subjects = subjects_for_student(student)

    arm = student.current_class_arm
    show_position = arm.show_position if arm else True
    full_design = exam_type == "FULL_TERM"

    columns = report_columns(term, exam_type) if full_design else []
    stats = None
    if full_design and arm:
        key = ("stats", arm.id, term.id, exam_type)
        if key not in cache:
            cache[key] = class_stats(arm, term, exam_type)
        stats = cache[key]

    results_table = []
    total_scores_sum = Decimal("0.00")
    graded_count = 0

    for subject in subjects:
        res = compute_subject_result(student, subject, term, exam_type)

        # Column display (weighted marks), matched by component name (Mid Term design).
        ca1 = ca2 = exam = Decimal("0.00")
        for p in res["parts"]:
            name = p["name"].upper()
            if "1ST" in name or "1CA" in name or "CA1" in name:
                ca1 = p["earned"]
            elif "2ND" in name or "2CA" in name or "CA2" in name:
                ca2 = p["earned"]
            elif "EXAM" in name:
                exam = p["earned"]

        if res["has_scores"]:
            total_scores_sum += res["total_score"]
            graded_count += 1

        row = {
            "subject": subject.name,
            "ca1": ca1,
            "ca2": ca2,
            "exam": exam,
            "total_score": res["total_score"],
            "grade_letter": res["grade_letter"],
            "remark": res["remark"],
            "parts": res["parts"],
            "teacher": subject_teacher_name(arm, subject),
            "has_scores": res["has_scores"],
        }

        if full_design:
            earned_by_id = {p["id"]: p["earned"] for p in res["parts"]}
            row["cells"] = [
                sum((earned_by_id.get(i, Decimal("0")) for i in col["ids"]), Decimal("0"))
                if res["has_scores"] else None
                for col in columns
            ]
            subject_stats = stats["subjects"].get(subject.id) if stats else None
            row["class_max"] = subject_stats["max"] if subject_stats else None
            row["class_min"] = subject_stats["min"] if subject_stats else None
            row["class_avg"] = subject_stats["avg"] if subject_stats else None
            # The class-position switch hides only the overall class position, never this one.
            row["sub_position"] = (
                subject_stats["positions"].get(student.id)
                if (subject_stats and res["has_scores"]) else None
            )

        results_table.append(row)

    overall_average = (
        (total_scores_sum / Decimal(graded_count)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if graded_count > 0
        else Decimal("0.00")
    )

    school_name = getattr(settings, 'SCHOOL_NAME', 'Aquila British International School')
    school_motto = getattr(settings, 'SCHOOL_MOTTO', 'Excellence in Knowledge and Character')
    skill_ratings = (
        StudentSkillRating.objects
        .filter(student=student, term=term, skill__is_active=True)
        .select_related("skill")
    )

    if show_position and arm is None:
        position, total_students = "N/A", 0
    elif show_position:
        key = ("positions", arm.id, term.id, exam_type)
        if key not in cache:
            cache[key] = class_positions(arm, term, exam_type)
        positions, total_students = cache[key]
        position = positions.get(student.id, "N/A")
    else:
        position = None
        total_students = Student.objects.filter(current_class_arm=arm).count()

    context = {
        "student": student,
        "term": term,
        "results_table": results_table,
        "overall_average": overall_average,
        "logo_cid": logo_cid,
        "logo_url": logo_url,
        "school_name": school_name,
        "school_motto": school_motto,
        "report_type": report_type,
        "exam_type": exam_type,
        "skill_ratings": skill_ratings,
        "out_of": out_of_for(term, exam_type),
        "grading_scale": list(
            GradingScale.objects.filter(exam_type=exam_type).order_by("-min_score")
        ),
        "position": position,
        "show_position": show_position,
        "total_students": total_students,
    }

    if full_design:
        subject_count = len(results_table)
        totals = list(stats["student_totals"].values()) if stats else []
        overall_grade = grade_for(overall_average, exam_type) if graded_count else None

        ratings = {r.skill_id: r.rating for r in skill_ratings}
        skills = list(Skill.objects.filter(is_active=True))

        def panel(category):
            return [{"name": s.name, "rating": ratings.get(s.id)} for s in skills if s.category == category]

        context.update({
            "columns": columns,
            "total_obtainable": out_of_for(term, exam_type) * subject_count,
            "total_obtained": total_scores_sum,
            "highest_in_class": max(totals) if totals else None,
            "lowest_in_class": min(totals) if totals else None,
            "overall_grade": overall_grade.grade_letter if overall_grade else None,
            "attendance": term_attendance(student, term),
            "resumption_date": term.next_term_begins,
            "head_of_school": HeadOfSchool.objects.filter(is_current=True).first(),
            "affective": panel("AFFECTIVE"),
            "psychomotor": panel("PSYCHOMOTOR"),
        })

    return context


def send_result_email(student, term) -> bool:
    """
    Generates a student's term result PDF and emails it to the guardian with an embedded logo.
    Returns True if sent successfully, False otherwise.
    """
    if isinstance(student, int):
        try:
            student = Student.objects.get(pk=student)
        except Student.DoesNotExist:
            logger.warning(f"Failed to send result email: Student ID {student} not found.")
            return False

    if isinstance(term, int):
        try:
            term = Term.objects.select_related("session").get(pk=term)
        except Term.DoesNotExist:
            logger.warning(f"Failed to send result email: Term ID {term} not found.")
            return False

    guardian_email = getattr(student, 'guardian_email', None)
    if not guardian_email:
        logger.warning(f"Failed to send result email: Student ID {student.id} ({student}) has no guardian_email.")
        return False

    try:
        school_name = getattr(settings, 'SCHOOL_NAME', 'Aquila British International School')
        student_display = student.full_name
        subject = f"[{school_name}] Term Result - {student_display}"

        logo_cid = "school_logo_cid"
        context = build_report_card_context(student, term, logo_cid=logo_cid)

        # Render HTML content for email body and PDF attachment
        html_content = render_to_string('academics/report_card.html', context)

        # Generate PDF in-memory
        pdf_bytes = render_html_to_pdf(html_content)

        # Build email message
        text_content = f"Dear Parent/Guardian,\n\nPlease find attached the term result for {student_display} for {term.name}.\n\nBest regards,\n{school_name}"
        from_email = getattr(settings, 'DEFAULT_FROM_EMAIL', None)

        email = EmailMultiAlternatives(
            subject=subject,
            body=text_content,
            from_email=from_email,
            to=[guardian_email]
        )
        email.attach_alternative(html_content, "text/html")

        # Attach PDF
        admission_num = getattr(student, 'admission_number', student.id)
        pdf_filename = f"Report_Card_{admission_num}_{term.name}.pdf"
        email.attach(pdf_filename, pdf_bytes, 'application/pdf')

        # Attach static/src/images/logo.jpg as inline CID
        logo_path = finders.find('src/images/logo.jpg')
        if logo_path and Path(logo_path).exists():
            with open(logo_path, 'rb') as img_f:
                logo_data = img_f.read()
                mime_image = MIMEImage(logo_data)
                mime_image.add_header('Content-ID', f'<{logo_cid}>')
                mime_image.add_header('Content-Disposition', 'inline', filename='logo.jpg')
                email.attach(mime_image)

        email.send(fail_silently=False)
        return True

    except Exception as e:
        logger.error(f"Error sending result email for student ID {getattr(student, 'id', student)}: {str(e)}", exc_info=True)
        return False