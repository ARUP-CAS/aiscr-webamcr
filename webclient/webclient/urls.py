"""
webclient URL Configuration

The `urlpatterns` list routes URLs to views. For more information please see:
https://docs.djangoproject.com/en/3.1/topics/http/urls/
Examples:
Function views
1. Add an import:  from my_app import views
2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
1. Add an import:  from other_app.views import Home
2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
1. Import the include() function: from django.urls import include, path
2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

import sys

from core import views as core_views
from core.decorators import odstavka_in_progress
from django.conf import settings
from django.contrib import admin
from django.urls import include, path, reverse_lazy
from django.views.generic import RedirectView, TemplateView
from oznameni import views as oznameni_views
from rosetta import views as rosetta_views
from uzivatel.views import (
    UserActivationView,
    UserLoginView,
    UserLogoutView,
    UserPasswordResetView,
    UserRegistrationView,
)

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("core.urls")),
    path("heslar/", include("heslar.urls")),
    path("oznameni/", include("oznameni.urls")),
    path("pian/", include("pian.urls")),
    path("projekt/", include("projekt.urls")),
    path("projekt/oznamovatel/edit/<str:ident_cely>", oznameni_views.edit, name="oznameni_edit"),
    path("pas/", include("pas.urls")),
    path("arch-z/", include("arch_z.urls")),
    path("", include("uzivatel.urls")),
    path("dokument/", include("dokument.urls")),
    path("nalez/", include("nalez.urls")),
    path("adb/", include("adb.urls")),
    path("komponenta/", include("komponenta.urls")),
    path("dj/", include("dj.urls")),
    path("historie/", include("historie.urls")),
    path(
        "accounts/register/",
        UserRegistrationView.as_view(),
        name="django_registration_register",
    ),
    path(
        "accounts/activate/complete/",
        odstavka_in_progress(TemplateView.as_view(template_name="django_registration/activation_complete.html")),
        name="django_registration_activation_complete",
    ),
    path(
        "accounts/register/complete/",
        odstavka_in_progress(TemplateView.as_view(template_name="django_registration/registration_complete.html")),
        name="django_registration_complete",
    ),
    path(
        "accounts/register/closed/",
        odstavka_in_progress(TemplateView.as_view(template_name="django_registration/registration_closed.html")),
        name="django_registration_disallowed",
    ),
    path("accounts/activate/", UserActivationView.as_view(), name="django_registration_activate"),
    path(
        "accounts/login/",
        UserLoginView.as_view(),
        name="django_authentication_login",
    ),
    path(
        "accounts/logout/",
        UserLogoutView.as_view(),
        name="logout",
    ),
    path("accounts/", include("django.contrib.auth.urls")),
    path("accounts/password_reset", UserPasswordResetView.as_view(), name="password_reset"),
    path("arch-z/lokalita/", include("lokalita.urls")),
    path("ext-zdroj/", include("ez.urls")),
    path("neident-akce/", include("neidentakce.urls")),
    path("notifikace-projekty/", include("notifikace_projekty.urls")),
    path("vypis/", include("vypis.urls")),
    path("i18n/", include("django.conf.urls.i18n")),
    path("pid/", include("pid.urls")),
    path("fedora/", include("fedora_management.urls")),
    path("healthcheck/", include("healthcheck.urls")),
    path("api/", include("api.urls")),
]

# Adresy balíčku Rosetta jsou vypsané zde místo include("rosetta.urls"), aby každá měla jediný vzor, a tím i jediný
# klíč v matici oprávnění. Adresu přidanou pozdější verzí balíčku je nutné doplnit sem a do matice.
if "rosetta" in settings.INSTALLED_APPS:
    rosetta_home_redirect = RedirectView.as_view(
        url=reverse_lazy("rosetta-file-list", kwargs={"po_filter": "project"}), permanent=False
    )
    urlpatterns += [
        path("rosetta/", rosetta_home_redirect, name="rosetta-old-home-redirect"),
        path("rosetta/files/", rosetta_home_redirect, name="rosetta-file-list-redirect"),
        path(
            "rosetta/files/<str:po_filter>/",
            core_views.TranslationFileListWithBackupView.as_view(),
            name="rosetta-file-list",
        ),
        path(
            "rosetta/files/<str:po_filter>/<str:lang_id>/<int:idx>/",
            core_views.TranslationFormWithBackupView.as_view(),
            name="rosetta-form",
        ),
        path(
            "rosetta/files/<str:po_filter>/<str:lang_id>/<int:idx>/download/",
            core_views.TranslationFileDownloadBackup.as_view(),
            name="rosetta-download-file",
        ),
        path("rosetta/translate/", rosetta_views.translate_text, name="rosetta.translate_text"),
    ]

# DEBUG chrání před zveřejněním toolbaru, INSTALLED_APPS před ImportError tam, kde balíček chybí
# (django-debug-toolbar je jen v requirements-dev.txt; settings docs i produkce mohou mít DEBUG=True).
if settings.DEBUG and "debug_toolbar" in settings.INSTALLED_APPS and not any("celery" in arg for arg in sys.argv):
    import debug_toolbar

    urlpatterns += [path("__debug__/", include(debug_toolbar.urls))]
