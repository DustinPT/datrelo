"""本地凭据加密工具。

使用 Fernet 对称加密保存远端存储的访问密钥，密钥文件保存在数据目录，
并限制为仅当前用户可读，避免凭据以明文形式落库。
"""

from __future__ import annotations

import os
from pathlib import Path

from cryptography.fernet import Fernet


class CredentialCipher:
    """基于本地密钥文件的对称加解密器。"""

    def __init__(self, key_file: Path) -> None:
        self.key_file = key_file
        self._fernet = Fernet(self._load_or_create_key())

    def _load_or_create_key(self) -> bytes:
        if self.key_file.exists():
            return self.key_file.read_bytes().strip()
        key = Fernet.generate_key()
        self.key_file.parent.mkdir(parents=True, exist_ok=True)
        self.key_file.write_bytes(key)
        # 仅允许当前用户读写
        os.chmod(self.key_file, 0o600)
        return key

    def encrypt(self, plaintext: str) -> str:
        """加密字符串并返回可存储的文本。"""
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")

    def decrypt(self, token: str) -> str:
        """解密由 :meth:`encrypt` 生成的文本。"""
        return self._fernet.decrypt(token.encode("ascii")).decode("utf-8")
