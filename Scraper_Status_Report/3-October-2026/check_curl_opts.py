import sys
from curl_cffi import curl

print("curl_cffi version constants:")
for k in dir(curl):
    if 'HTTP_VERSION' in k or 'VERSION_1' in k:
        print(k, getattr(curl, k))
