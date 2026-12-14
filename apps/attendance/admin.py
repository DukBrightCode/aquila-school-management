from django.contrib import admin
from .models import AttendanceRecord, DailyAttendance, ClassTermAttendance, StudentTermAttendance


class AttendanceRecordInline(admin.TabularInline):
    model = AttendanceRecord
    extra = 0


@admin.register(DailyAttendance)
class DailyAttendanceAdmin(admin.ModelAdmin):
    list_display = ("class_arm", "date", "marked_by", "created_at")
    list_filter = ("class_arm", "date")
    inlines = [AttendanceRecordInline]


@admin.register(AttendanceRecord)
class AttendanceRecordAdmin(admin.ModelAdmin):
    list_display = ("student", "daily_attendance", "status")
    list_filter = ("status", "daily_attendance__date", "daily_attendance__class_arm")
    search_fields = ("student__user__first_name", "student__user__last_name", "student__admission_number")
    

@admin.register(ClassTermAttendance)
class ClassTermAttendanceAdmin(admin.ModelAdmin):
    list_display = ("class_arm", "term", "times_opened")
    list_editable = ("times_opened",)
    list_filter = ("term", "class_arm")
    search_fields = ("class_arm__name", "term__name", "term__session__name")
    ordering = ("-term__id", "class_arm")


@admin.register(StudentTermAttendance)
class StudentTermAttendanceAdmin(admin.ModelAdmin):
    list_display = ("student", "term", "times_present")
    list_editable = ("times_present",)
    list_filter = ("term", "student__current_class_arm")
    search_fields = ("student__first_name", "student__last_name", "student__admission_number")
    ordering = ("-term__id", "student__last_name", "student__first_name")