# Audience slugs os-webview matches against the visitor's segments from sfapi's
# /api/v1/personalization. No imports, so any app's models can use these.
ACCOUNT_AUDIENCE_CHOICES = [
    ('role:anonymous', 'Role — Signed out'),
    ('role:student', 'Role — Student'),
    ('role:instructor', 'Role — Instructor (verified)'),
    ('role:admin', 'Role — Administrator / librarian / designer'),
    ('status:verified', 'Status — Instructor verified'),
    ('status:pending', 'Status — Instructor verification pending'),
    ('school:assignable', 'School — Already uses Assignable'),
    ('adopter:yes', 'Adoption — Already adopted a book'),
    ('adopter:current', 'Adoption — Confirmed for this school year'),
    ('adopter:renewal_due', 'Adoption — Due to renew: not confirmed this school year (includes lapsed)'),
    ('adopter:lapsed', 'Adoption — Lapsed: last confirmed two or more school years ago'),
    ('assignable:user', 'Assignable — This person uses Assignable'),
]

# A submitted form's answer wins; otherwise a signed-in non-student's school decides.
LEVEL_CHOICES = [
    ('level:higher_ed', 'Higher education'),
    ('level:k12', 'K12'),
]
LEVEL_AUDIENCE_CHOICES = [(slug, 'Level — {}'.format(label)) for slug, label in LEVEL_CHOICES]
