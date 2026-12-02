"""Dated, conservative upstream version policy, not a vulnerability scanner."""
import platform, re, sqlite3, ssl, sys
from xml.parsers import expat
REVIEW_DATE = '2026-12-02'
PYTHON_FLOORS = {(3,12):16,(3,13):18,(3,14):10,(3,15):2}
TLS_FLOORS = {(3,5):10,(4,0):4,(4,1):1}


def openssl_release():
    """Normalise CPython's historical five-field OpenSSL tuple.

    OpenSSL 3+ encodes MAJOR.MINOR.PATCH as (major, minor, 0, patch, 0).
    Require the linked library's release string to agree, rejecting prerelease
    and unknown encodings rather than guessing a security patch level.
    """
    version = ssl.OPENSSL_VERSION_INFO
    match = re.match(r"^OpenSSL ([0-9]+)\.([0-9]+)\.([0-9]+)(?:\s|$)", ssl.OPENSSL_VERSION)
    if not match or len(version) != 5:
        return None
    major, minor, fix, patch, status = version
    release = (major, minor, patch)
    if major < 3 or fix != 0 or status != 0 or tuple(map(int, match.groups())) != release:
        return None
    return release


def report():
    checks=[]
    def add(name,current,ok,required):
        checks.append({'name':name,'current':current,'status':'meets_reviewed_floor' if ok else 'upgrade_or_vendor_review_required','required':required})
    py=sys.version_info; floor=PYTHON_FLOORS.get(py[:2])
    add('CPython',platform.python_version(),platform.python_implementation()=='CPython' and floor is not None and py[2]>=floor and py.releaselevel=='final','3.12.16 / 3.13.18 / 3.14.10 / 3.15.2 or later in the respective branch')
    add('SQLite',sqlite3.sqlite_version,sqlite3.sqlite_version_info >= (3,54,1),'3.54.1 or later')
    add('Expat',expat.EXPAT_VERSION,expat.version_info >= (2,11,0),'2.11.0 or later')
    tls=openssl_release(); floor=TLS_FLOORS.get(tls[:2]) if tls is not None else None
    add('TLS',ssl.OPENSSL_VERSION,tls is not None and floor is not None and tls[2]>=floor,'3.5.10 / 4.0.4 / 4.1.1 released 1 Dec; other branches (including upstream EOL 3.0) require vendor review')
    return {'review_date':REVIEW_DATE,'interpreter':sys.executable,'meets_reviewed_floors':all(c['status']=='meets_reviewed_floor' for c in checks),'checks':checks,'limitations':'Version-only policy; distributor backports, OS, browser, uv, optional drivers and subsequent advisories require separate verification. Passing is not a security certification.'}
