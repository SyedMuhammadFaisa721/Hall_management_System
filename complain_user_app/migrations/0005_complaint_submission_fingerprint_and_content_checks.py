import complain_user_app.models
import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('complain_user_app', '0004_complain_box_booking_reference_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='complain_box',
            name='submission_fingerprint',
            field=models.CharField(blank=True, db_index=True, max_length=64),
        ),
        migrations.AlterField(
            model_name='complain_box',
            name='evidence',
            field=models.FileField(
                blank=True,
                null=True,
                upload_to='complain_evidence/',
                validators=[
                    django.core.validators.FileExtensionValidator(['jpg', 'jpeg', 'png', 'pdf']),
                    complain_user_app.models.validate_evidence_size,
                    complain_user_app.models.validate_evidence_content,
                ],
            ),
        ),
        migrations.AlterField(
            model_name='complain_box',
            name='voice_complain',
            field=models.FileField(
                blank=True,
                null=True,
                upload_to='voice_complains/',
                validators=[
                    django.core.validators.FileExtensionValidator(['m4a', 'mp4', 'mp3', 'ogg', 'wav', 'webm']),
                    complain_user_app.models.validate_voice_complain_size,
                    complain_user_app.models.validate_voice_complain_content,
                ],
            ),
        ),
    ]
