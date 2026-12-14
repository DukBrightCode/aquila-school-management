import base64
import io
from django.contrib import admin
from django import forms
from django.utils.html import format_html
from PIL import Image
from .models import (
    AssessmentType, GradingScale, Score, PredefinedRemark, StudentReportRemark,
    Skill, StudentSkillRating, ClassSubjectTeacher, ResultRelease, HeadOfSchool
)


@admin.register(AssessmentType)
class AssessmentTypeAdmin(admin.ModelAdmin):
    #list_display = ("name", "term", "max_score", "weight_percentage", "is_active")
    #list_filter = ("term", "is_active")
    list_display = ("name", "term", "exam_type", "max_score", "weight_percentage", "is_active")
    list_filter = ("exam_type", "term", "is_active")
    search_fields = ("name",)


@admin.register(GradingScale)
class GradingScaleAdmin(admin.ModelAdmin):
    list_display = ("grade_letter", "min_score", "max_score", "remark")
    ordering = ("-min_score",)


@admin.register(Score)
class ScoreAdmin(admin.ModelAdmin):
    list_display = ("student", "subject", "class_arm", "term", "assessment_type", "exam_type", "score_value", "entered_by")
    list_filter = ("term", "subject", "class_arm", "exam_type")
    search_fields = ("student__admission_number", "student__user__first_name", "student__user__last_name")


@admin.register(PredefinedRemark)
class PredefinedRemarkAdmin(admin.ModelAdmin):
    list_display = ('text', 'type')
    list_filter = ('type',)
    search_fields = ('text',)


@admin.register(StudentReportRemark)
class StudentReportRemarkAdmin(admin.ModelAdmin):
    list_display = ('student', 'term', 'date_printed')
    search_fields = ('student__user__first_name', 'student__user__last_name', 'student__admission_number')


# ---------- NEW: Skills and Behaviour ----------

@admin.register(Skill)
class SkillAdmin(admin.ModelAdmin):
    #list_display = ("name", "is_active", "display_order", "created_by")
    #list_editable = ("is_active", "display_order")
    #list_filter = ("is_active",)
    list_display = ("name", "category", "is_active", "display_order")
    list_editable = ("category", "is_active", "display_order")
    list_filter = ("category", "is_active")
    
    search_fields = ("name",)
    ordering = ("display_order", "name")

    def save_model(self, request, obj, form, change):
        if not change and not obj.created_by:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(StudentSkillRating)
class StudentSkillRatingAdmin(admin.ModelAdmin):
    list_display = ("student", "term", "skill", "rating", "rated_by")
    list_filter = ("term", "skill", "rating")
    search_fields = ("student__user__first_name", "student__user__last_name",
                     "student__admission_number")
    
@admin.register(ClassSubjectTeacher)
class ClassSubjectTeacherAdmin(admin.ModelAdmin):
    list_display = ("class_arm", "subject", "teacher", "teacher_name")
    list_filter = ("class_arm",)
    search_fields = ("subject__name", "teacher_name")
    
@admin.register(ResultRelease)
class ResultReleaseAdmin(admin.ModelAdmin):
    list_display = ("class_arm", "term", "exam_type", "is_released", "released_at")
    list_filter = ("term", "exam_type", "is_released") 
    
class HeadOfSchoolForm(forms.ModelForm):
    signature_file = forms.ImageField(
        required=False,
        help_text="Upload a clear picture of the signature (PNG or JPG). It is stored safely in the database.",
    )

    class Meta:
        model = HeadOfSchool
        fields = ("name", "title", "is_current")

    def save(self, commit=True):
        obj = super().save(commit=False)
        upload = self.cleaned_data.get("signature_file")
        if upload:
            image = Image.open(upload).convert("RGBA")
            image.thumbnail((400, 150))
            buffer = io.BytesIO()
            image.save(buffer, format="PNG")
            obj.signature_data = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()
        if commit:
            obj.save()
        return obj


@admin.register(HeadOfSchool)
class HeadOfSchoolAdmin(admin.ModelAdmin):
    form = HeadOfSchoolForm
    list_display = ("name", "title", "is_current", "has_signature")
    list_editable = ("is_current",)
    list_filter = ("is_current",)
    search_fields = ("name", "title")
    readonly_fields = ("signature_preview",)
    fields = ("name", "title", "is_current", "signature_file", "signature_preview")

    @admin.display(boolean=True, description="Signature")
    def has_signature(self, obj):
        return bool(obj.signature_data)

    @admin.display(description="Current Signature Preview")
    def signature_preview(self, obj):
        if obj.signature_data:
            
            return format_html(
                '<img src="{}" style="max-height: 90px; border: 1px solid #ccc; padding: 4px; background: #fff;" />',
                obj.signature_data,
            )
        return "No signature uploaded yet."   
