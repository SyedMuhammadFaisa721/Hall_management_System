from django.contrib import admin
from .models import staff, newbooking , expense , InventoryCategory , Inventory , payment , Hall_portion


class complain_boxAdmin(admin.ModelAdmin):
    list_display = ('complain_id', 'customer_name', 'subject','created_at')
    list_filter = ('status', 'created_at')
    search_fields = ('complain_id', 'customer_name', 'customer_email', 'subject')

admin.site.register(newbooking)
admin.site.register(staff)
admin.site.register(expense)
admin.site.register(InventoryCategory)
admin.site.register(Inventory)
admin.site.register(payment)
admin.site.register(Hall_portion)


# Register your models here.
