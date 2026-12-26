"""访问密码。放到服务器上以后，谁连得上谁就能删数据，所以要有一道门；只在本机用可以不设。

登录成功发一个 cookie，里面是到期时间和签名，服务端不用记：重启不用重新登录，改了密码旧的就全部作废。
"""

from __future__ import annotations

import hashlib
import hmac
import time

COOKIE_NAME = "label_yolo_session"
MAX_AGE_SECONDS = 30 * 24 * 3600


class SessionKeeper:
    def __init__(self, password: str | None) -> None:
        self._password = password.encode("utf-8") if password else None
        # 故意用算得慢的办法从密码得到签名的钥匙：有人拿到了 cookie，也很难反推出密码
        self._key = hashlib.scrypt(self._password, salt=b"label-yolo", n=2**14, r=8, p=1) if self._password else b""

    @property
    def required(self) -> bool:
        return self._password is not None

    def matches(self, password: str) -> bool:
        return self._password is not None and hmac.compare_digest(password.encode("utf-8"), self._password)

    def issue(self) -> str:
        expires = str(int(time.time()) + MAX_AGE_SECONDS)
        return f"{expires}.{self._sign(expires)}"

    def valid(self, token: str | None) -> bool:
        if not self.required:
            return True
        expires, _, signature = (token or "").partition(".")
        genuine = hmac.compare_digest(signature.encode("utf-8"), self._sign(expires).encode("utf-8"))
        return genuine and expires.isdigit() and int(expires) > time.time()

    def _sign(self, expires: str) -> str:
        return hmac.new(self._key, expires.encode("utf-8"), hashlib.sha256).hexdigest()
