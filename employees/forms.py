from django import forms
from django.contrib.auth.models import User
from .models import Employee
from .models import UserProfile
from .models import LeaveRequest
from .models import Notification

class ProfilePhotoForm(forms.ModelForm):
    class Meta:
        model = UserProfile
        fields = ['photo']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['photo'].widget = forms.ClearableFileInput(attrs={'class': 'form-control'})
        self.fields['photo'].widget.template_name = 'employees/widgets/custom_clearable_file_input.html'
        
class EmployeeForm(forms.ModelForm):
    class Meta:
        model = Employee
        fields = [
            'employee_id',
            'name',
            'profile_photo',
            'email',
            'phone',
            'department',
            'position',
            'salary',
            'joining_date',
            'status'
        ]

        widgets = {
            'joining_date': forms.DateInput(
                attrs={'type': 'date'}
            ),

        'salary': forms.NumberInput(
            attrs={
                'step': '0.01',
                'min': '0'
            }
        ),
}

class SendEmailForm(forms.Form):
    RECIPIENT_CHOICES = [
        ('single', 'Single Employee'),
        ('all', 'All Employees'),
    ]

    recipient_type = forms.ChoiceField(
        choices=RECIPIENT_CHOICES,
        widget=forms.RadioSelect,
        initial='single',
    )
    employee = forms.ModelChoiceField(
        queryset=Employee.objects.all(),
        required=False,
        label='Select Employee',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    subject = forms.CharField(
        max_length=200,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Subject'}),
    )
    message = forms.CharField(
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 6, 'placeholder': 'Write your message...'}),
    )

    def clean(self):
        cleaned_data = super().clean()
        recipient_type = cleaned_data.get('recipient_type')
        employee = cleaned_data.get('employee')

        if recipient_type == 'single' and not employee:
            raise forms.ValidationError('Please select an employee to email.')

        return cleaned_data

class LeaveRequestForm(forms.ModelForm):
    class Meta:
        model = LeaveRequest
        fields = ['leave_type', 'start_date', 'end_date', 'reason', 'emergency_contact']
        widgets = {
            'leave_type': forms.Select(attrs={'class': 'form-select'}),
            'start_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'end_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'reason': forms.Textarea(attrs={'class': 'form-control', 'rows': 4, 'placeholder': 'Reason for leave...'}),
            'emergency_contact': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Contact number during leave'}),
        }

    def clean(self):
        cleaned_data = super().clean()
        start = cleaned_data.get('start_date')
        end = cleaned_data.get('end_date')

        if start and end and end < start:
            raise forms.ValidationError('End date cannot be before start date.')

        return cleaned_data

class NotificationForm(forms.Form):
    RECIPIENT_CHOICES = [
        ('single', 'Single Employee'),
        ('all', 'All Employees'),
    ]

    recipient_type = forms.ChoiceField(
        choices=RECIPIENT_CHOICES,
        widget=forms.RadioSelect,
        initial='all',
    )
    user = forms.ModelChoiceField(
    queryset=User.objects.filter(groups__name='Staff').exclude(is_superuser=True),
    required=False,
    label='Select Employee',
    widget=forms.Select(attrs={'class': 'form-select'}),
    )
    priority = forms.ChoiceField(
        choices=Notification.PRIORITY_CHOICES,
        widget=forms.Select(attrs={'class': 'form-select'}),
        initial='normal',
    )
    title = forms.CharField(
        max_length=200,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Notification title'}),
    )
    message = forms.CharField(
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 5, 'placeholder': 'Notification message...'}),
    )

    def clean(self):
        cleaned_data = super().clean()
        recipient_type = cleaned_data.get('recipient_type')
        user = cleaned_data.get('user')

        if recipient_type == 'single' and not user:
            raise forms.ValidationError('Please select an employee.')

        return cleaned_data