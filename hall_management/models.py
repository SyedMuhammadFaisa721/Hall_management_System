from django.conf import settings
from django.db import models
from django.utils import timezone
from django.core.validators import MaxValueValidator, MinValueValidator
from datetime import datetime
from decimal import Decimal

# START: Booking/payment method backend
PAYMENT_METHOD_CHOICES = [
    ('cash', 'Cash'),
    ('Bank Transfer', 'Bank transfer'),
    ('card', 'Card'),
    ('Online', 'Online'),
]
# END: Booking/payment method backend

class Hall_portion(models.Model):
     portion_name = models.CharField(max_length=10 , null=False)
     portion_capacity = models.PositiveBigIntegerField()
     portion_status = models.CharField(max_length=20 
                                       , choices=[('Active','Active'), ('Inactive','Inactive')], default='Active')
     def __str__(self):
         return f'Portion: {self.portion_name}'
class newbooking(models.Model):
    booking_id     = models.CharField(max_length=40 , primary_key=True, editable=False)
    created_at     = models.DateField(auto_now_add=True)
    customer_name  = models.CharField(max_length=100)
    phone_number   = models.CharField(max_length=12)
    nic_number     = models.CharField(max_length=15 , blank=True , default='NIC Not Provided')
    customer_email = models.EmailField()
    event_name     = models.CharField(max_length=100)
    event_type     = models.CharField(max_length=100)
    event_date     = models.DateField()
    event_guest    = models.IntegerField(null=False)
    event_hall     = models.ManyToManyField(Hall_portion , related_name='booked_halls')
    special_req    = models.CharField(max_length=500 , blank=True , default='No Special Requirements')
    hall_price     = models.IntegerField(null=False)
    status         = models.CharField(max_length=20)
    event_time     = models.CharField(max_length=8, 
                                      choices=[('Day','Day'), ('Night','Night')],
                                      default = 'Night')
    payment_status = models.CharField(max_length=20 , default="Pending")
    service = models.CharField(max_length=20 , choices= [('Table Service','Table Service'), ('Buffet Service','Buffet Service')], default='Buffet Service')
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHOD_CHOICES, blank=True, default='')
    # START: Booking advance amount backend
    advance_amount = models.PositiveIntegerField(blank=True, null=True)
    # END: Booking advance amount backend

    @property
    def recorded_payment_total(self):
        total = self.payments.exclude(refference_num='None').aggregate(
            total=models.Sum('amount'),
        )['total']
        return total or Decimal('0')

    @property
    def remaining_balance(self):
        balance = (
            Decimal(self.hall_price)
            - Decimal(self.advance_amount or 0)
            - self.recorded_payment_total
        )
        return max(balance, Decimal('0'))

    def save(self , *args ,**kwargs):
        if not self.booking_id:
            current_year = datetime.now().year
            last_booking = newbooking.objects.filter(
                booking_id__startswith = f'BK-{current_year}'
            ).order_by("-booking_id").first()
            if last_booking:
                last_number = int(
                    last_booking.booking_id.split("-")[-1]
                )
                new_number = last_number + 1
            else:
                new_number = 1
            self.booking_id = (
                f"BK-{current_year}-{new_number:03d}"
            )
        super().save(*args , **kwargs)
    def __str__(self):
        return self.booking_id

# START: Booking change history backend.
class BookingChangeHistory(models.Model):
    booking = models.ForeignKey(
        newbooking,
        on_delete=models.CASCADE,
        related_name='change_history',
    )
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='booking_changes',
    )
    actor_name = models.CharField(max_length=150)
    actor_role = models.CharField(max_length=30)
    changes = models.JSONField(default=list)
    changed_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-changed_at', '-pk']

    def __str__(self):
        return f'{self.booking.booking_id} changed by {self.actor_role}'
# END: Booking change history backend.

# START: Settings page backend models
class HallMasterUserPreferences(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='hallmaster_preferences',
    )
    phone = models.CharField(max_length=30, blank=True)
    email_notifications = models.BooleanField(default=True)
    booking_alerts = models.BooleanField(default=True)
    payment_alerts = models.BooleanField(default=True)
    reminder_alerts = models.BooleanField(default=False)
    compact_mode = models.BooleanField(default=False)
    desktop_sidebar = models.BooleanField(default=True)

    def __str__(self):
        return f'Preferences for {self.user}'


class HallMasterWorkspaceSettings(models.Model):
    BOOKING_STATUS_CHOICES = [
        ('Pending', 'Pending'),
        ('Confirmed', 'Confirmed'),
    ]
    CURRENCY_CHOICES = [
        ('PKR', 'PKR — Pakistani Rupee'),
        ('USD', 'USD — US Dollar'),
    ]

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    venue_name = models.CharField(max_length=150, default='Royal Palace Hall')
    venue_phone = models.CharField(max_length=30, default='+92 21 3586 2200')
    venue_email = models.EmailField(default='events@royalpalace.pk')
    venue_capacity = models.PositiveIntegerField(default=600)
    venue_address = models.CharField(max_length=255, default='Plot 18, Shahrah-e-Faisal')
    venue_city = models.CharField(max_length=100, default='Karachi, Pakistan')
    booking_duration = models.PositiveSmallIntegerField(
        default=6,
        validators=[MinValueValidator(1), MaxValueValidator(24)],
    )
    advance_percent = models.PositiveSmallIntegerField(
        default=30,
        validators=[MaxValueValidator(100)],
    )
    default_status = models.CharField(
        max_length=20,
        choices=BOOKING_STATUS_CHOICES,
        default='Pending',
    )
    cancellation_policy = models.TextField(
        default='Deposits are refundable up to 30 days before the event.',
    )
    currency = models.CharField(
        max_length=3,
        choices=CURRENCY_CHOICES,
        default='PKR',
    )
    payment_methods = models.CharField(
        max_length=200,
        default='Cash, bank transfer, card and online',
    )
    invoice_prefix = models.CharField(max_length=20, default='INV-')
    tax_rate = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    payment_terms = models.PositiveSmallIntegerField(default=14)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    def __str__(self):
        return 'HallMaster workspace settings'
# END: Settings page backend models.

class expense(models.Model):
    expense_id      = models.CharField(max_length=10 , primary_key=True , editable=False)
    def save(self , *args ,**kwargs):
            if not self.expense_id:
                current_year = datetime.now().year
                last_booking = expense.objects.filter(
                    expense_id__startswith = f'EXP-{current_year}'
                ).order_by("-expense_id").first()
                if last_booking:
                    last_number = int(
                        last_booking.expense_id.split("-")[-1]
                    )
                    new_number = last_number + 1
                else:
                    new_number = 1
                self.expense_id = (
                    f"EXP-{current_year}-{new_number:03d}"
                )
            super().save(*args , **kwargs)
    expense_title   = models.CharField(max_length=100)
    expense_category= models.CharField(max_length=50)
    date            = models.DateField()
    amount          = models.IntegerField(null= False)
    paid_by         = models.CharField(max_length=30)
    status          = models.CharField(max_length=20)
    def __str__(self):
        return self.expense_id

class staff(models.Model):
    staff_id        = models.CharField(max_length=10 ,primary_key=True , editable=False)
    def save(self , *args ,**kwargs):
                if not self.staff_id:
                    last_booking = staff.objects.filter(
                        staff_id__startswith = f'ST-'
                    ).order_by("-staff_id").first()
                    if last_booking:
                        last_number = int(
                            last_booking.staff_id.split("-")[-1]
                        )
                        new_number = last_number + 1
                    else:
                        new_number = 1
                    self.staff_id = (
                        f"ST-{new_number:03d}"
                    )
                super().save(*args , **kwargs)
    staff_name      = models.CharField(max_length=40)
    staff_email     = models.EmailField(null = True)
    staff_number    = models.CharField(max_length=13)
    staff_role      = models.CharField(max_length=30)
    staff_nic_num   = models.CharField(max_length=16 , unique=True , null=False)
    staff_status    = models.CharField(max_length=10)
    staff_join_date = models.DateField(default=timezone.now)
    category        = models.CharField(max_length=20 , default='worker')
    manager_email_verified = models.BooleanField(default=False, editable=False)
    Salary_status   = models.CharField(
        max_length=20,
        choices=[('Paid', 'Paid'), ('Unpaid', 'Unpaid')],
        default='Unpaid',
    )
    def __str__(self):
         return self.staff_id
class InventoryCategory(models.Model):
    category_name       = models.CharField(max_length=20)
    def __str__(self):
         return self.category_name
class Inventory(models.Model):
    inventory_name      = models.CharField(max_length=20)
    category            = models.ForeignKey(InventoryCategory , on_delete= models.CASCADE)
    inventory_quantity  = models.IntegerField()
    available_quantity  = models.IntegerField()
    damage_quantity     = models.IntegerField()
    def __str__(self):
         return self.inventory_name
class payment(models.Model):
     payment_id = models.CharField(max_length= 40 ,primary_key=True , editable=False)
     def save(self , *args ,**kwargs):
                          
                          if not self.payment_id:
                              current_year = datetime.now().year
                              current_day = datetime.today()
                              month_name = current_day.strftime('%b')
                              last_booking = payment.objects.filter(
                                  payment_id__startswith = f'PAY-{month_name}-{current_year}'
                              ).order_by("-payment_id").first()
                              if last_booking:
                                  last_number = int(
                                      last_booking.payment_id.split("-")[-1]
                                  )
                                  new_number = last_number + 1
                              else:
                                  new_number = 1
                              self.payment_id = (
                                  f"PAY-{month_name}-{current_year}-{new_number:03d}"
                              )
                          super().save(*args , **kwargs)
     booking = models.ForeignKey(newbooking , on_delete=models.CASCADE , related_name='payments')
     payment_date =  models.DateField(default=timezone.now )
     method = models.CharField(max_length=20, choices=PAYMENT_METHOD_CHOICES)
     amount = models.DecimalField(max_digits=12 , decimal_places=2)
     refference_num = models.CharField(max_length=40)
     payment_status = models.CharField(max_length=30)
     created_at = models.DateTimeField(default = timezone.now ,editable= False)
     # START: Payment remaining amount calculation
     @property
     def remaining_amount(self):
          return self.amount - (self.booking.advance_amount or 0)
     # END: Payment remaining amount calculation
     def __str__(self):
          return self.payment_id   

class IpLoginLockout(models.Model):
    BLOCK_STAGE_CHOICES = [
        (0, 'Initial attempts'),
        (1, '30-minute block'),
        (2, '1-day block'),
        (3, 'Permanent block'),
    ]

    ip_address = models.GenericIPAddressField(primary_key=True)
    failed_attempts = models.PositiveSmallIntegerField(default=0)
    block_stage = models.PositiveSmallIntegerField(
        choices=BLOCK_STAGE_CHOICES,
        default=0,
    )
    blocked_until = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']
        verbose_name = 'IP login lockout'
        verbose_name_plural = 'IP login lockouts'

    def __str__(self):
        return f'{self.ip_address} ({self.get_block_stage_display()})'



# Create your models here.
