import json
import csv

from io import BytesIO
from datetime import date

from django.contrib.auth.decorators import login_required, user_passes_test
from django.core.exceptions import PermissionDenied

from django.core.mail import send_mail
from .forms import SendEmailForm

from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.models import User
from django.contrib.auth import update_session_auth_hash

from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable
)
from reportlab.lib.styles import (  # type: ignore[reportMissingImports]
    getSampleStyleSheet,
    ParagraphStyle,
)
from reportlab.lib.enums import TA_CENTER, TA_RIGHT, TA_LEFT
from django.http import HttpResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.db.models import Q, Count, Sum, Avg
from django.core.paginator import Paginator
from openpyxl import Workbook
from django.contrib import messages

from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required

from .models import Employee, Department, UserProfile
from .forms import EmployeeForm, SendEmailForm, ProfilePhotoForm

from .models import LeaveRequest
from .forms import LeaveRequestForm
from django.core.mail import send_mail
from django.conf import settings as django_settings
from itertools import groupby
from django.utils import timezone

from .models import Notification
from .forms import NotificationForm

def is_admin(user):
    return user.groups.filter(name='Admin').exists() or user.is_superuser

@login_required
@user_passes_test(is_admin, login_url='no_permission')
def notification_history(request):
    all_sent = Notification.objects.filter(
        sender=request.user
    ).order_by('-created_at', 'title')

    grouped = {}
    for n in all_sent:
        key = (n.title, n.message, n.priority, n.created_at.replace(microsecond=0))
        if key not in grouped:
            grouped[key] = {
                'title': n.title,
                'message': n.message,
                'priority': n.priority,
                'created_at': n.created_at,
                'ids': [],
            }
        grouped[key]['ids'].append(n.id)

    batches = sorted(grouped.values(), key=lambda b: b['created_at'], reverse=True)

    return render(request, 'employees/notification_history.html', {
        'batches': batches,
    })

# ─── ADMIN: Delete Notification History (selected or all) ───
@login_required
@user_passes_test(is_admin, login_url='no_permission')
def delete_notification_history(request):
    if request.method == 'POST':
        delete_all = request.POST.get('delete_all')
        selected = request.POST.getlist('selected_batches')

        if delete_all == '1':
            deleted_count, _ = Notification.objects.filter(sender=request.user).delete()
            messages.success(request, f'All notification history deleted ({deleted_count} record(s)).')
        elif selected:
            all_ids = []
            for group in selected:
                all_ids.extend(group.split(','))
            deleted_count, _ = Notification.objects.filter(id__in=all_ids, sender=request.user).delete()
            messages.success(request, f'{len(selected)} notification(s) deleted.')
        else:
            messages.warning(request, 'No notifications selected.')

    return redirect('notification_history')


# ─── STAFF: Delete My Notifications (selected or all) ───
@login_required
def delete_my_notifications(request):
    if request.method == 'POST':
        delete_all = request.POST.get('delete_all')
        selected_ids = request.POST.getlist('selected_ids')

        if delete_all == '1':
            deleted_count, _ = Notification.objects.filter(recipient=request.user).delete()
            messages.success(request, f'All notifications deleted ({deleted_count}).')
        elif selected_ids:
            deleted_count, _ = Notification.objects.filter(id__in=selected_ids, recipient=request.user).delete()
            messages.success(request, f'{deleted_count} notification(s) deleted.')
        else:
            messages.warning(request, 'No notifications selected.')

    return redirect('all_notifications')


# ─── ADMIN: Send Notification ───
@login_required
@user_passes_test(is_admin, login_url='no_permission')
def send_notification(request):
    if request.method == 'POST':
        form = NotificationForm(request.POST)

        if form.is_valid():
            recipient_type = form.cleaned_data['recipient_type']
            priority = form.cleaned_data['priority']
            title = form.cleaned_data['title']
            message = form.cleaned_data['message']

            if recipient_type == 'single':
                recipients = [form.cleaned_data['user']]
            else:
                recipients = list(User.objects.filter(groups__name='Staff').exclude(is_superuser=True))

            if not recipients:
                messages.warning(request, 'No recipients found.')
                return redirect('send_notification')

            # Create in-app notifications
            notif_objs = [
                Notification(sender=request.user, recipient=user, title=title, message=message, priority=priority)
                for user in recipients
            ]
            Notification.objects.bulk_create(notif_objs)

            # Send emails too
            recipient_emails = [u.email for u in recipients if u.email]
            if recipient_emails:
                priority_prefix = {
                    'urgent': '🚨 URGENT: ',
                    'important': '⚠️ IMPORTANT: ',
                    'normal': '',
                }.get(priority, '')

                try:
                    send_mail(
                        subject=f'{priority_prefix}{title}',
                        message=message,
                        from_email=None,
                        recipient_list=recipient_emails,
                        fail_silently=True,
                    )
                except Exception:
                    pass

            messages.success(request, f'Notification sent to {len(recipients)} recipient(s).')
            return redirect('send_notification')
    else:
        form = NotificationForm()

    return render(request, 'employees/send_notification.html', {'form': form})


# ─── Notification Bell Dropdown (AJAX-friendly) ───
@login_required
def notification_list(request):
    notifications = Notification.objects.filter(recipient=request.user)[:10]
    unread_count = Notification.objects.filter(recipient=request.user, is_read=False).count()

    return render(request, 'employees/notification_list.html', {
        'notifications': notifications,
        'unread_count': unread_count,
    })


# ─── Mark a Notification as Read ───
@login_required
def mark_notification_read(request, id):
    notification = get_object_or_404(Notification, id=id, recipient=request.user)
    notification.is_read = True
    notification.save()
    return redirect('all_notifications')


# ─── Mark All as Read ───
@login_required
def mark_all_read(request):
    Notification.objects.filter(recipient=request.user, is_read=False).update(is_read=True)
    return redirect('all_notifications')


# ─── Full Notifications Page ───
@login_required
def all_notifications(request):
    notifications = Notification.objects.filter(recipient=request.user)
    return render(request, 'employees/all_notifications.html', {'notifications': notifications})

# ─── STAFF: Apply for Leave ───
@login_required
def apply_leave(request):
    if request.method == 'POST':
        form = LeaveRequestForm(request.POST)
        if form.is_valid():
            leave = form.save(commit=False)
            leave.user = request.user
            leave.save()

            # Notify all Admins
            admin_emails = list(
                User.objects.filter(groups__name='Admin').exclude(email='').values_list('email', flat=True)
            )
            if admin_emails:
                try:
                    send_mail(
                        subject=f'New Leave Request from {request.user.username}',
                        message=(
                            f'{request.user.username} has applied for {leave.get_leave_type_display()}.\n\n'
                            f'From: {leave.start_date}\nTo: {leave.end_date}\n'
                            f'Reason: {leave.reason}\n\n'
                            f'Please review it in the app.'
                        ),
                        from_email=None,
                        recipient_list=admin_emails,
                        fail_silently=True,
                    )
                except Exception:
                    pass

            messages.success(request, 'Leave request submitted successfully.')
            return redirect('my_leaves')
    else:
        form = LeaveRequestForm()

    return render(request, 'employees/apply_leave.html', {'form': form})


# ─── STAFF: View My Own Leave Requests ───
@login_required
def my_leaves(request):
    leaves = LeaveRequest.objects.filter(user=request.user)
    return render(request, 'employees/my_leaves.html', {'leaves': leaves})


# ─── ADMIN: View All Leave Requests ───
@login_required
@user_passes_test(is_admin, login_url='no_permission')
def leave_requests(request):
    status_filter = request.GET.get('status', '')

    leaves = LeaveRequest.objects.select_related('user').all()

    if status_filter:
        leaves = leaves.filter(status=status_filter)

    pending_count  = LeaveRequest.objects.filter(status='pending').count()
    approved_count = LeaveRequest.objects.filter(status='approved').count()
    rejected_count = LeaveRequest.objects.filter(status='rejected').count()

    return render(request, 'employees/leave_requests.html', {
        'leaves': leaves,
        'status_filter': status_filter,
        'pending_count': pending_count,
        'approved_count': approved_count,
        'rejected_count': rejected_count,
    })


# ─── ADMIN: Approve / Reject a Leave Request ───
@login_required
@user_passes_test(is_admin, login_url='no_permission')
def review_leave(request, id, action):
    leave = get_object_or_404(LeaveRequest, id=id)

    if action not in ['approve', 'reject']:
        messages.error(request, 'Invalid action.')
        return redirect('leave_requests')

    if request.method == 'POST':
        leave.status = 'approved' if action == 'approve' else 'rejected'
        leave.admin_remarks = request.POST.get('admin_remarks', '')
        leave.reviewed_by = request.user
        leave.reviewed_on = timezone.now()
        leave.save()

        # Notify the staff member
        if leave.user.email:
            try:
                send_mail(
                    subject=f'Your Leave Request has been {leave.status.title()}',
                    message=(
                        f'Hi {leave.user.username},\n\n'
                        f'Your {leave.get_leave_type_display()} request '
                        f'({leave.start_date} to {leave.end_date}) has been {leave.status}.\n\n'
                        f'Remarks: {leave.admin_remarks or "None"}\n\n'
                        f'Reviewed by: {request.user.username}'
                    ),
                    from_email=None,
                    recipient_list=[leave.user.email],
                    fail_silently=True,
                )
            except Exception:
                pass

        messages.success(request, f'Leave request {leave.status}.')
        return redirect('leave_requests')

    return render(request, 'employees/review_leave.html', {'leave': leave, 'action': action})

@login_required
def profile(request):
    user_role = 'Admin' if is_admin(request.user) else 'Staff'
    user_profile, created = UserProfile.objects.get_or_create(user=request.user)

    password_form = PasswordChangeForm(request.user)
    photo_form = ProfilePhotoForm(instance=user_profile)

    if request.method == 'POST':

        if 'change_password' in request.POST:
            password_form = PasswordChangeForm(request.user, request.POST)
            if password_form.is_valid():
                user = password_form.save()
                update_session_auth_hash(request, user)
                messages.success(request, 'Password updated successfully.')
                return redirect('profile')
            else:
                messages.error(request, 'Please correct the password errors below.')

        elif 'upload_photo' in request.POST:
            photo_form = ProfilePhotoForm(request.POST, request.FILES, instance=user_profile)
            if photo_form.is_valid():
                photo_form.save()
                messages.success(request, 'Profile photo updated successfully.')
                return redirect('profile')
            else:
                messages.error(request, 'Please upload a valid image.')

    password_form.fields['old_password'].widget.attrs.update({'class': 'form-control'})
    password_form.fields['new_password1'].widget.attrs.update({'class': 'form-control'})
    password_form.fields['new_password2'].widget.attrs.update({'class': 'form-control'})

    return render(request, 'employees/profile.html', {
        'user_role': user_role,
        'form': password_form,
        'photo_form': photo_form,
        'user_profile': user_profile,
    })

@login_required
@user_passes_test(is_admin, login_url='/no-permission/')
def send_email(request):
    if request.method == 'POST':
        form = SendEmailForm(request.POST)

        if form.is_valid():
            recipient_type = form.cleaned_data['recipient_type']
            subject = form.cleaned_data['subject']
            message = form.cleaned_data['message']

            if recipient_type == 'single':
                employee = form.cleaned_data['employee']
                recipient_list = [employee.email]
            else:
                recipient_list = list(
                    Employee.objects.exclude(email='').values_list('email', flat=True)
                )

            if not recipient_list:
                messages.warning(request, 'No valid email addresses found.')
                return redirect('send_email')

            try:
                send_mail(
                    subject=subject,
                    message=message,
                    from_email=None,  # uses DEFAULT_FROM_EMAIL
                    recipient_list=recipient_list,
                    fail_silently=False,
                )
                messages.success(
                    request,
                    f'Email sent successfully to {len(recipient_list)} recipient(s).'
                )
                return redirect('send_email')

            except Exception as e:
                messages.error(request, f'Failed to send email: {str(e)}')

    else:
        form = SendEmailForm()

    return render(request, 'employees/send_email.html', {'form': form})

@login_required
def salary_slip_pdf(request, id):
    employee = get_object_or_404(Employee, id=id)

    buffer = BytesIO()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=20 * mm,
        leftMargin=20 * mm,
        topMargin=20 * mm,
        bottomMargin=20 * mm,
    )

    styles = getSampleStyleSheet()

    # ── Custom styles ──────────────────────────
    company_style = ParagraphStyle(
        'CompanyName', parent=styles['Normal'],
        fontSize=20, fontName='Helvetica-Bold',
        textColor=colors.HexColor('#1a1a2e'),
        alignment=TA_CENTER, spaceAfter=2,
    )
    subtitle_style = ParagraphStyle(
        'Subtitle', parent=styles['Normal'],
        fontSize=10, textColor=colors.HexColor('#555555'),
        alignment=TA_CENTER, spaceAfter=2,
    )
    slip_title_style = ParagraphStyle(
        'SlipTitle', parent=styles['Normal'],
        fontSize=13, fontName='Helvetica-Bold',
        textColor=colors.white, alignment=TA_CENTER,
    )
    section_header_style = ParagraphStyle(
        'SectionHeader', parent=styles['Normal'],
        fontSize=10, fontName='Helvetica-Bold',
        textColor=colors.HexColor('#1a1a2e'), spaceAfter=4,
    )
    footer_style = ParagraphStyle(
        'Footer', parent=styles['Normal'],
        fontSize=8, textColor=colors.HexColor('#888888'),
        alignment=TA_CENTER,
    )

    # ── Salary calculations ─────────────────────
    gross_salary     = float(employee.salary)
    basic_salary     = round(gross_salary * 0.50, 2)
    hra              = round(gross_salary * 0.20, 2)
    transport        = round(gross_salary * 0.10, 2)
    medical          = round(gross_salary * 0.05, 2)
    other_allowance  = round(gross_salary - basic_salary - hra - transport - medical, 2)
    pf_deduction     = round(basic_salary * 0.12, 2)
    tax_deduction    = round(gross_salary * 0.10, 2)
    total_deductions = round(pf_deduction + tax_deduction, 2)
    net_salary       = round(gross_salary - total_deductions, 2)

    today      = date.today()
    month_year = today.strftime('%B %Y')

    # ── Build PDF story ─────────────────────────
    story = []

    # Company header
    story.append(Paragraph('Your Company Name', company_style))
    story.append(Paragraph('123 Business Park, Ahmedabad, Gujarat - 380001', subtitle_style))
    story.append(Paragraph('HR Department  |  hr@yourcompany.com', subtitle_style))
    story.append(Spacer(1, 6 * mm))
    story.append(HRFlowable(width='100%', thickness=1, color=colors.HexColor('#1a1a2e')))
    story.append(Spacer(1, 4 * mm))

    # Slip title banner
    title_table = Table(
        [[Paragraph(f'SALARY SLIP — {month_year.upper()}', slip_title_style)]],
        colWidths=['100%'],
    )
    title_table.setStyle(TableStyle([
        ('BACKGROUND',    (0, 0), (-1, -1), colors.HexColor('#1a1a2e')),
        ('TOPPADDING',    (0, 0), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
    ]))
    story.append(title_table)
    story.append(Spacer(1, 6 * mm))

    # Employee info table
    story.append(Paragraph('Employee Information', section_header_style))
    info_data = [
        ['Employee ID',  employee.employee_id,      'Department', employee.department.name],
        ['Name',         employee.name,              'Position',   employee.position],
        ['Email',        employee.email,             'Phone',      employee.phone],
        ['Joining Date', str(employee.joining_date), 'Status',     'Active' if employee.status else 'Inactive'],
    ]
    info_table = Table(info_data, colWidths=[38*mm, 57*mm, 38*mm, 57*mm])
    info_table.setStyle(TableStyle([
        ('FONTNAME',       (0, 0), (0, -1), 'Helvetica-Bold'),
        ('FONTNAME',       (2, 0), (2, -1), 'Helvetica-Bold'),
        ('FONTSIZE',       (0, 0), (-1, -1), 9),
        ('TEXTCOLOR',      (0, 0), (0, -1),  colors.HexColor('#555555')),
        ('TEXTCOLOR',      (2, 0), (2, -1),  colors.HexColor('#555555')),
        ('ROWBACKGROUNDS', (0, 0), (-1, -1), [colors.HexColor('#f7f7f7'), colors.white]),
        ('GRID',           (0, 0), (-1, -1), 0.5, colors.HexColor('#dddddd')),
        ('TOPPADDING',     (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING',  (0, 0), (-1, -1), 5),
        ('LEFTPADDING',    (0, 0), (-1, -1), 6),
    ]))
    story.append(info_table)
    story.append(Spacer(1, 6 * mm))

    # Earnings & Deductions table
    story.append(Paragraph('Earnings & Deductions', section_header_style))
    earn_ded_data = [
        ['Earnings', '', 'Deductions', ''],
        ['Basic Salary',    f'Rs. {basic_salary:,.2f}',    'Provident Fund (12%)', f'Rs. {pf_deduction:,.2f}'],
        ['HRA (20%)',       f'Rs. {hra:,.2f}',             'Income Tax (10%)',     f'Rs. {tax_deduction:,.2f}'],
        ['Transport (10%)', f'Rs. {transport:,.2f}',       '', ''],
        ['Medical (5%)',    f'Rs. {medical:,.2f}',         '', ''],
        ['Other Allowance', f'Rs. {other_allowance:,.2f}', '', ''],
    ]
    earn_ded_table = Table(earn_ded_data, colWidths=[57*mm, 38*mm, 57*mm, 38*mm])
    earn_ded_table.setStyle(TableStyle([
        ('BACKGROUND',    (0, 0), (1, 0), colors.HexColor('#e8f4fd')),
        ('BACKGROUND',    (2, 0), (3, 0), colors.HexColor('#fdecea')),
        ('FONTNAME',      (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE',      (0, 0), (-1, -1), 9),
        ('GRID',          (0, 0), (-1, -1), 0.5, colors.HexColor('#dddddd')),
        ('ROWBACKGROUNDS',(0, 1), (-1, -1), [colors.white, colors.HexColor('#fafafa')]),
        ('TOPPADDING',    (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('LEFTPADDING',   (0, 0), (-1, -1), 6),
        ('ALIGN',         (1, 0), (1, -1), 'RIGHT'),
        ('ALIGN',         (3, 0), (3, -1), 'RIGHT'),
    ]))
    story.append(earn_ded_table)
    story.append(Spacer(1, 4 * mm))

    # Net salary bar
    net_style = ParagraphStyle(
        'NetSalary', parent=styles['Normal'],
        fontSize=11, fontName='Helvetica-Bold',
        textColor=colors.white, alignment=TA_LEFT,
    )
    net_r = ParagraphStyle('NR',  parent=net_style, alignment=TA_RIGHT)
    net_data = [[
        Paragraph('Gross Salary',      net_style),
        Paragraph(f'Rs. {gross_salary:,.2f}',      net_r),
        Paragraph('Total Deductions',  net_style),
        Paragraph(f'Rs. {total_deductions:,.2f}',  net_r),
        Paragraph('Net Salary',        net_style),
        Paragraph(f'Rs. {net_salary:,.2f}',        net_r),
    ]]
    net_table = Table(net_data, colWidths=[32*mm, 28*mm, 36*mm, 28*mm, 28*mm, 38*mm])
    net_table.setStyle(TableStyle([
        ('BACKGROUND',    (0, 0), (-1, -1), colors.HexColor('#1a1a2e')),
        ('TOPPADDING',    (0, 0), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ('LEFTPADDING',   (0, 0), (-1, -1), 6),
        ('RIGHTPADDING',  (0, 0), (-1, -1), 6),
    ]))
    story.append(net_table)
    story.append(Spacer(1, 10 * mm))

    # Footer
    story.append(HRFlowable(width='100%', thickness=0.5, color=colors.HexColor('#cccccc')))
    story.append(Spacer(1, 3 * mm))
    story.append(Paragraph(
        f'Generated on {today.strftime("%d %B %Y")}  •  This is a system-generated salary slip.',
        footer_style,
    ))

    # Build and return PDF
    doc.build(story)
    buffer.seek(0)

    filename = f"salary_slip_{employee.employee_id}_{today.strftime('%Y%m')}.pdf"
    response = HttpResponse(buffer, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response

@login_required
def export_employees_csv(request):

    search = request.GET.get('search', '')
    department = request.GET.get('department', '')

    employees = Employee.objects.all()

    # Search
    if search:
        employees = employees.filter(
            Q(name__icontains=search) |
            Q(email__icontains=search) |
            Q(employee_id__icontains=search) |
            Q(position__icontains=search)
        )

    # Department filter
    if department:
        employees = employees.filter(
            department__id=department
        )

    response = HttpResponse(
        content_type='text/csv'
    )

    response['Content-Disposition'] = (
        'attachment; filename="employees.csv"'
    )

    writer = csv.writer(response)

    # CSV header
    writer.writerow([
        'Employee ID',
        'Name',
        'Email',
        'Phone',
        'Department',
        'Position',
        'Salary',
        'Joining Date',
        'Status'
    ])

    # Employee data
    for employee in employees:

        writer.writerow([
            employee.employee_id,
            employee.name,
            employee.email,
            employee.phone,
            employee.department.name,
            employee.position,
            employee.salary,
            employee.joining_date,
            'Active' if employee.status else 'Inactive'
        ])

    return response

@login_required
def export_employees_excel(request):

    search = request.GET.get('search', '')
    department = request.GET.get('department', '')

    employees = Employee.objects.all()

    # Search
    if search:
        employees = employees.filter(
            Q(name__icontains=search) |
            Q(email__icontains=search) |
            Q(employee_id__icontains=search) |
            Q(position__icontains=search)
        )

    # Department filter
    if department:
        employees = employees.filter(
            department__id=department
        )

    # Create Excel workbook
    workbook = Workbook()

    worksheet = workbook.active
    worksheet.title = "Employees"

    # Header
    worksheet.append([
        'Employee ID',
        'Name',
        'Email',
        'Phone',
        'Department',
        'Position',
        'Salary',
        'Joining Date',
        'Status'
    ])

    # Employee data
    for employee in employees:

        worksheet.append([
            employee.employee_id,
            employee.name,
            employee.email,
            employee.phone,
            employee.department.name,
            employee.position,
            float(employee.salary),
            employee.joining_date,
            'Active' if employee.status else 'Inactive'
        ])

    # Automatically adjust column widths
    for column in worksheet.columns:

        max_length = 0

        column_letter = column[0].column_letter

        for cell in column:

            if cell.value:
                max_length = max(
                    max_length,
                    len(str(cell.value))
                )

        worksheet.column_dimensions[
            column_letter
        ].width = max_length + 2

    # Response
    response = HttpResponse(
        content_type=(
            'application/vnd.openxmlformats-officedocument.'
            'spreadsheetml.sheet'
        )
    )

    response['Content-Disposition'] = (
        'attachment; filename="employees.xlsx"'
    )

    workbook.save(response)

    return response

def login_view(request):

    if request.user.is_authenticated:
        return redirect('dashboard')

    if request.method == 'POST':

        username = request.POST.get('username')
        password = request.POST.get('password')

        user = authenticate(
            request,
            username=username,
            password=password
        )

        if user is not None:

            login(request, user)

            return redirect('dashboard')

        else:

            return render(
                request,
                'employees/login.html',
                {
                    'error': 'Invalid username or password'
                }
            )

    return render(
        request,
        'employees/login.html'
    )

def logout_view(request):

    logout(request)

    return redirect('login')

# Employee List + Search
@login_required
def employee_list(request):

    # Get values from URL
    search = request.GET.get('search', '')
    department = request.GET.get('department', '')
    status = request.GET.get('status', '')
    sort = request.GET.get('sort', '')


    # Get all employees
    employees = Employee.objects.all()


    # -------------------------
    # Search
    # -------------------------

    if search:

        employees = employees.filter(
            Q(name__icontains=search) |
            Q(email__icontains=search) |
            Q(employee_id__icontains=search) |
            Q(position__icontains=search)
        )


    # -------------------------
    # Department Filter
    # -------------------------

    if department:

        employees = employees.filter(
            department_id=department
        )


    # -------------------------
    # Status Filter
    # -------------------------

    if status == 'active':

        employees = employees.filter(
            status=True
        )

    elif status == 'inactive':

        employees = employees.filter(
            status=False
        )


    # -------------------------
    # Sorting
    # -------------------------

    if sort == 'name':

        employees = employees.order_by('name')

    elif sort == 'salary_high':

        employees = employees.order_by('-salary')

    elif sort == 'salary_low':

        employees = employees.order_by('salary')

    elif sort == 'joining_new':

        employees = employees.order_by('-joining_date')

    elif sort == 'joining_old':

        employees = employees.order_by('joining_date')


    # -------------------------
    # Departments
    # -------------------------

    departments = Department.objects.all()


    # -------------------------
    # Counts
    # -------------------------

    total_count = Employee.objects.count()

    filtered_count = employees.count()

    active_count = Employee.objects.filter(
        status=True
    ).count()

    inactive_count = Employee.objects.filter(
        status=False
    ).count()

    department_count = Department.objects.count()


    # -------------------------
    # Pagination
    # -------------------------

    paginator = Paginator(
        employees,
        10
    )

    page_number = request.GET.get('page')

    page_obj = paginator.get_page(
        page_number
    )


    # -------------------------
    # Send data to template
    # -------------------------
    is_admin_user = is_admin(request.user)

    return render(
        request,
        'employees/employee_list.html',
        {
            'employees': employees,
            'page_obj': page_obj,

            'search': search,

            'department': department,

            'status': status,

            'sort': sort,

            'departments': departments,

            'total_count': total_count,

            'filtered_count': filtered_count,

            'active_count': active_count,
            'inactive_count': inactive_count,
            'department_count': department_count,

            'is_admin_user': is_admin_user,
        }
    )

@login_required
def employee_detail(request, id):

    employee = Employee.objects.get(id=id)

    monthly_salary = employee.salary / 12

    is_admin_user = is_admin(request.user)
    
    return render(
        request,
        'employees/employee_detail.html',
        {
            'employee': employee,
            'monthly_salary': monthly_salary,
            'is_admin_user': is_admin_user,
        }
    )

# Add Employee
@login_required
def add_employee(request):

    if request.method == 'POST':

        form = EmployeeForm(
            request.POST,
            request.FILES
        )

        if form.is_valid():

            employee = form.save()

            messages.success(
                request,
                f'Employee "{employee.name}" added successfully.'
            )

            return redirect('employee_list')
        else:
            print("FORM IS INVALID")
            print(form.errors)

    else:

        form = EmployeeForm()

    return render(
        request,
        'employees/add_employee.html',
        {'form': form}
    )

# Edit Employee
@login_required
@user_passes_test(is_admin, login_url='/no-permission/')
def edit_employee(request, id):

    employee = Employee.objects.get(id=id)

    if request.method == 'POST':

        form = EmployeeForm(
            request.POST,
            request.FILES,
            instance=employee
        )

        if form.is_valid():

            form.save()

            messages.success(
                request,
                f'Employee "{employee.name}" updated successfully.'
            )

            return redirect(
                'employee_detail',
                id=employee.id
            )

    else:

        form = EmployeeForm(
            instance=employee
        )

    return render(
        request,
        'employees/edit_employee.html',
        {
            'form': form,
            'employee': employee
        }
    )


# Delete Employee
@login_required
@user_passes_test(is_admin, login_url='/no-permission/')
def delete_employee(request, id):

    employee = Employee.objects.get(id=id)

    if request.method == 'POST':

        employee_name = employee.name

        employee.delete()

        messages.success(
            request,
            f'Employee "{employee_name}" deleted successfully.'
        )

        return redirect('employee_list')

    return render(
        request,
        'employees/delete_employee.html',
        {
            'employee': employee
        }
    )

@login_required
@user_passes_test(is_admin, login_url='/no-permission/')
def bulk_delete_employees(request):
    if request.method == 'POST':
        selected_ids = request.POST.getlist('selected_ids')

        if not selected_ids:
            messages.warning(request, 'No employees selected for deletion.')
            return redirect('employee_list')

        # Security: ensure all values are valid integers
        try:
            id_list = [int(i) for i in selected_ids]
        except ValueError:
            messages.error(request, 'Invalid selection.')
            return redirect('employee_list')

        deleted_count, _ = Employee.objects.filter(id__in=id_list).delete()
        messages.success(request, f'{deleted_count} employee(s) deleted successfully.')

    return redirect('employee_list')

# Dashboard
@login_required
def dashboard(request):

    # Employee counts

    total_employees = Employee.objects.count()

    active_employees = Employee.objects.filter(
        status=True
    ).count()

    inactive_employees = Employee.objects.filter(
        status=False
    ).count()


    # Salary statistics

    total_salary = Employee.objects.aggregate(
        total=Sum('salary')
    )['total'] or 0

    average_salary = Employee.objects.aggregate(
        average=Avg('salary')
    )['average'] or 0


    # Employees by department

    departments = (
        Employee.objects
        .values('department__name')
        .annotate(total=Count('id'))
        .order_by('-total')
    )


    # Data for department chart

    department_data = [
        {
            'name': item['department__name'],
            'total': item['total']
        }
        for item in departments
    ]


    # Data for status chart

    status_data = [
        {
            'label': 'Active',
            'value': active_employees
        },
        {
            'label': 'Inactive',
            'value': inactive_employees
        }
    ]


    context = {

        'total_employees': total_employees,

        'active_employees': active_employees,

        'inactive_employees': inactive_employees,

        'total_salary': total_salary,

        'average_salary': average_salary,

        'departments': departments,

        'department_data': department_data,

        'status_data': status_data,

    }


    return render(
        request,
        'employees/dashboard.html',
        context
    )
def no_permission(request):
    return render(request, 'employees/no_permission.html')