import mimetypes

from django.conf import settings
from django.http import Http404
from django.views.static import serve


# Python 3.10 may not know WebP without a system MIME database.
mimetypes.add_type('image/webp', '.webp')


def serve_media_file(request, path):
    if not getattr(settings, 'SERVE_MEDIA_FILES', settings.DEBUG):
        raise Http404
    return serve(request, path, document_root=settings.MEDIA_ROOT)
