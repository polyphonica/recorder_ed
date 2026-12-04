"""
The first Course Terms and Conditions (version 1), linked from every course's
enrolment form. Production had none, so the terms link showed "not available".

Only created if no course terms exist yet, so it never replaces later versions.
Later versions are added as new CourseTermsAndConditions rows, not by editing this.
"""
from django.db import migrations

TERMS = """# Course Terms and Conditions

These terms apply when you enrol yourself, or a child in your care, on an online course on RECORDER-ED. They sit alongside our general [Terms and Conditions](/core/terms/) and [Privacy Policy](/core/privacy/). Where they differ, these course terms apply to courses.

## 1. Acceptance of Terms

1.1. By ticking the acceptance box and enrolling on a course, you agree to these terms. Please read them before you enrol.

1.2. The version in force when you enrol applies to that enrolment.

## 2. Enrolment and Payment

2.1. Your enrolment is confirmed once payment has been received in full, or straight away for a free course or one made free by a voucher.

2.2. Prices are shown in British pounds (£) and include any applicable taxes.

2.3. Payments are processed securely by our payment provider, Stripe. We do not store your card details.

2.4. Part of each course fee is a platform fee, which covers the cost of running RECORDER-ED. The rest goes to the teacher who created the course.

2.5. Vouchers and discount codes are subject to their own conditions, such as an expiry date, and cannot be exchanged for cash.

## 3. Access to Your Course

3.1. Once enrolled, you can work through the course at your own pace, on any device, for as long as the course is offered on RECORDER-ED.

3.2. Your enrolment is personal to you, or to the child you enrolled. Please do not share your account or course content with anyone else.

3.3. If a teacher withdraws a course, we will give enrolled students reasonable notice where we can. If a course you paid for is withdrawn within 12 months of your enrolment, you are entitled to a full refund of the amount you paid, including the platform fee. Contact us to claim it.

3.4. Teachers may update, correct or reorganise course content over time.

## 4. Seven-Day Trial and Refunds

4.1. **Seven-day trial:** if you cancel within 7 days of enrolling, you will be refunded **the amount you paid, minus the platform fee**, whatever progress you have made. The platform fee is not refundable. Cancel from **My Courses** using **Cancel enrollment**. Your access to the course ends when you cancel.

4.2. **After 7 days**, refunds are not normally given. You may still send a cancellation request with your reason; we review each request and may give a full or partial refund at our discretion, for example if a technical fault on our side stopped you using the course.

4.3. Refunds are made to the original payment method and usually take 5 to 10 working days to arrive.

4.4. Refunds are not given because a course turned out easier or harder than you expected, or because of a preference for a different teaching style. Please read the course description, level and lesson list before enrolling; many courses have free preview lessons.

## 5. Your Progress and Certificates

5.1. Your progress is saved as you mark lessons complete. Where a lesson has a quiz, you need to pass the quiz before that lesson counts as complete.

5.2. When you have completed every lesson, you can claim a certificate of completion from the course's **Progress** page.

5.3. Certificates confirm that the course was completed on RECORDER-ED. They are not a formal qualification, and are not accredited by an examination board unless the course description says so.

5.4. Each certificate has a unique number that anyone can check on our certificate verification page.

## 6. Children and Age Ratings

6.1. Children under 18 do not have their own accounts. A parent or legal guardian enrols them from the parent's account and is responsible for their use of the course.

6.2. Courses carry an age rating. Courses rated 13+ or 16+ ask a parent to confirm they are happy for a younger child to take them. Courses rated 18+ are not available to anyone under 18.

6.3. Parents are responsible for supervising their child's practice and use of the course.

## 7. Messaging Your Teacher

7.1. You can ask the course teacher questions about the course through RECORDER-ED. Teachers aim to reply when they can, but replies are not guaranteed within a set time.

7.2. Please keep messages polite and about the course. We may restrict messaging, or end an enrolment without refund, in cases of abusive or inappropriate behaviour.

## 8. Intellectual Property

8.1. Course content, including videos, text, sheet music, recordings and downloads, belongs to the teacher who created it or to the people who licensed it to them.

8.2. You may use course content for your own learning only. You may not copy, record, share, resell or publish it without the teacher's written permission.

## 9. Your Equipment

9.1. You need a suitable device, an up-to-date web browser and an internet connection to take a course. Problems with your own equipment or connection are not grounds for a refund.

## 10. Liability

10.1. RECORDER-ED provides a platform that connects students with independent teachers. Teachers are responsible for the content of their courses.

10.2. Courses are provided "as is". We do not promise any particular learning outcome or exam result.

10.3. Nothing in these terms limits liability that cannot be limited by law, including for death or personal injury caused by negligence, or your statutory rights as a consumer.

10.4. Otherwise, our total liability to you in connection with a course is limited to the amount you paid for it.

## 11. Data Protection

11.1. We process your personal data in line with UK GDPR and our Privacy Policy.

11.2. The course teacher can see your name and your progress on their course, so they can support your learning.

## 12. Changes to These Terms

12.1. We may update these terms from time to time. The terms in force when you enrolled continue to apply to that enrolment.

## 13. Disputes

13.1. If something goes wrong, please contact us first so we can try to put it right.

13.2. These terms are governed by the laws of England and Wales, and disputes are subject to the jurisdiction of the courts of England and Wales.

## 14. Contact

Questions about these terms or a course: support@recorder-ed.com, or use **Contact Support** on the website.

## 15. Severability

If any part of these terms is found to be unenforceable, the rest remains in force.

---

**By ticking the acceptance box and enrolling, you confirm that you have read, understood and agree to these Course Terms and Conditions.**
"""


def create_terms(apps, schema_editor):
    Terms = apps.get_model('courses', 'CourseTermsAndConditions')
    if not Terms.objects.exists():
        Terms.objects.create(version=1, content=TERMS, is_current=True)


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0025_drop_old_quiz_tables'),
    ]

    operations = [
        migrations.RunPython(create_terms, migrations.RunPython.noop),
    ]
