"""
Office Security Service
Word (.docx), Excel (.xlsx), PPT (.pptx) 编辑限制免密脱壳与打开密码解密
"""

import os
import re
import zipfile
import io
from typing import Dict, Any, Optional, List
import olefile
import msoffcrypto


class OfficeSecurityService:
    @staticmethod
    def check_wps_drm(input_path: str) -> bool:
        """检测是否为 WPS 专有账号/云端 DRM 安全保护文档"""
        try:
            if olefile.isOleFile(input_path):
                with olefile.OleFileIO(input_path) as ole:
                    for entry in ole.listdir():
                        entry_str = "/".join(entry)
                        if "WpsTransform" in entry_str or "WpsSecurityInfo" in entry_str:
                            return True
        except Exception:
            pass
        return False

    @staticmethod
    def remove_office_restrictions(input_path: str, output_path: str) -> Dict[str, Any]:
        """
        免密一键移除 Word、Excel、PPT 的编辑限制、工作表保护与工作簿保护
        针对:
        - Word: documentProtection (限制编辑/只读保护)
        - Excel: sheetProtection (工作表保护), workbookProtection (工作簿保护), fileSharing
        - PPT: modifyVerifier (修改限制)
        100% 无需原密码，秒级解除
        """
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"文件不存在: {input_path}")
            
        ext = os.path.splitext(input_path)[1].lower()
        if ext not in [".docx", ".xlsx", ".pptx", ".xlsm"]:
            raise ValueError(f"仅支持 .docx, .xlsx, .pptx, .xlsm 格式的免密解限，当前格式: {ext}")

        # 1. 优先检测是否为 WPS 专有 DRM 云控加密
        if OfficeSecurityService.check_wps_drm(input_path):
            raise PermissionError(
                "检测到该文档受 WPS 专有账号/云端权限管控 (WpsSecurityInfo)，非普通 Office 密码加密。密钥绑定在金山云端与原账号授权中，任何本地第三方软件均无法脱机无证解密。需在原授权设备上使用原 WPS 账号登录后另存为普通无保护文档。"
            )

        # 2. 检测是否为标准微软打开密码加密（OLE 复合包）
        if olefile.isOleFile(input_path):
            try:
                with olefile.OleFileIO(input_path) as ole:
                    entries = [e[0] for e in ole.listdir()]
                    if "EncryptedPackage" in entries or "EncryptionInfo" in entries:
                        raise PermissionError("该 Office 文档设置了强制【打开密码】（非只读/编辑限制），必须使用正确的打开密码才能解密读取内容。")
            except PermissionError:
                raise
            except Exception:
                pass

        # 3. 校验是否为合法 OpenXML 格式
        if not zipfile.is_zipfile(input_path):
            raise ValueError("无法解析该文件结构（非标准 .docx/.xlsx/.pptx 压缩包，可能是损坏文件或被重命名为 docx 的旧版 doc 文件）。")

        cleaned_tags = 0
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        with zipfile.ZipFile(input_path, 'r') as zin:
            with zipfile.ZipFile(output_path, 'w', zipfile.ZIP_DEFLATED) as zout:
                for item in zin.infolist():
                    data = zin.read(item.filename)
                    if item.filename.endswith('.xml'):
                        text = data.decode('utf-8', errors='ignore')
                        original_len = len(text)
                        
                        patterns = [
                            r'<[^>]*:sheetProtection[^>]*/>',
                            r'<sheetProtection[^>]*/>',
                            r'<[^>]*:workbookProtection[^>]*/>',
                            r'<workbookProtection[^>]*/>',
                            r'<[^>]*:documentProtection[^>]*/>',
                            r'<documentProtection[^>]*/>',
                            r'<[^>]*:writeProtection[^>]*/>',
                            r'<writeProtection[^>]*/>',
                            r'<[^>]*:modifyVerifier[^>]*/>',
                            r'<modifyVerifier[^>]*/>',
                            r'<[^>]*:fileSharing[^>]*/>',
                            r'<fileSharing[^>]*/>'
                        ]
                        for p in patterns:
                            text, count = re.subn(p, '', text)
                            cleaned_tags += count
                            
                        if len(text) != original_len:
                            data = text.encode('utf-8')
                    zout.writestr(item, data)

        if cleaned_tags > 0:
            msg = f"成功解除限制！已彻底清除 {cleaned_tags} 处编辑限制与工作表保护锁"
        else:
            msg = "该文档本身未包含任何编辑限制或工作表保护标记，文件已是可编辑状态"

        return {
            "output_path": output_path,
            "cleaned_tags": cleaned_tags,
            "message": msg
        }

    @staticmethod
    def decrypt_office_password(input_path: str, output_path: str, password: str) -> Dict[str, Any]:
        """使用已知密码永久解密 Office 文档"""
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"文件不存在: {input_path}")

        if OfficeSecurityService.check_wps_drm(input_path):
            raise PermissionError(
                "检测到该文档受 WPS 专有账号/云端权限管控 (WpsSecurityInfo)，非普通密码加密，无法通过密码直接脱壳。"
            )
            
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        with open(input_path, "rb") as f_in:
            try:
                office_file = msoffcrypto.OfficeFile(f_in)
                if not office_file.is_encrypted():
                    with open(output_path, "wb") as f_out:
                        f_in.seek(0)
                        f_out.write(f_in.read())
                    return {"output_path": output_path, "message": "该文档未设置打开密码"}
                
                office_file.load_key(password=password)
                with open(output_path, "wb") as f_out:
                    office_file.decrypt(f_out)
            except Exception as e:
                if "password" in str(e).lower() or "key" in str(e).lower():
                    raise PermissionError("密码错误，解密失败")
                raise e
                
        return {"output_path": output_path, "message": "已成功永久移除打开密码"}

    @staticmethod
    def encrypt_office_password(input_path: str, output_path: str, password: str) -> Dict[str, Any]:
        """为 Word / Excel / PPT（OOXML 格式）设置打开密码（标准 Agile 加密，Office 与 WPS 均可打开）"""
        from msoffcrypto.format.ooxml import OOXMLFile

        ext = os.path.splitext(input_path)[1].lower()
        if ext not in [".docx", ".xlsx", ".xlsm", ".pptx"]:
            raise ValueError("仅支持为 .docx / .xlsx / .xlsm / .pptx 设置打开密码，旧版 .doc/.xls/.ppt 请先另存为新格式")
        if olefile.isOleFile(input_path):
            raise ValueError("该文档已经设置了打开密码，请先移除原密码再重新加密")
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        with open(input_path, "rb") as f_in, open(output_path, "wb") as f_out:
            OOXMLFile(f_in).encrypt(password, f_out)
        return {"output_path": output_path, "message": "已设置打开密码"}

    @staticmethod
    def crack_office_password(input_path: str, output_path: str, mode: str = "smart", hints: Optional[str] = None) -> Dict[str, Any]:
        """离线字典与纯数字尝试破解 Office 打开密码"""
        import time
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"文件不存在: {input_path}")

        # 检查是否为 WPS 专有云端 DRM
        if OfficeSecurityService.check_wps_drm(input_path):
            return {
                "found": False,
                "password": None,
                "output_path": None,
                "attempts": 0,
                "elapsed_seconds": 0.0,
                "message": "检测到该文档受 WPS 专有账号/云端权限管控 (WpsTransform / WpsSecurityInfo)，其密钥由金山云端服务器或账号授权签发，非普通离线密码加密，无法通过密码字典或暴力穷举破解。"
            }

        candidates = []
        common_weak = [
            '123456', '12345678', '123456789', '888888', '666666', '000000', '111111',
            '123123', '5201314', '1234', '0000', '1111', '8888', '9999', '6666',
            '168168', '6688', '8866', '12345', '54321', '987654321', '1314',
            'admin', 'password', 'root', 'guest', '123456a', 'abc123', 'qwerty',
            'default', 'pass', 'test', '88888888', '66666666', '112233', '121212',
            '00000000', '123321', '654321', '1234567', 'password1', 'admin123'
        ]

        if mode == "digits4":
            candidates = [f"{i:04d}" for i in range(10000)]
        elif mode == "years":
            candidates = [str(y) for y in range(1950, 2031)]
            common_days = ['0101', '0102', '0501', '1001', '1231']
            for y in range(1980, 2010):
                for md in common_days:
                    candidates.append(f"{y}{md}")
        else:
            candidates.extend(common_weak)
            candidates.extend([str(y) for y in range(1970, 2031)])
            if hints:
                parts = [p.strip() for p in hints.replace(',', ' ').replace(';', ' ').split() if p.strip()]
                for p in parts:
                    candidates.append(p)
                    candidates.append(p.lower())
                    candidates.append(p.upper())
                    for suffix in ['123', '888', '666', '1', '12', '2024', '2025', '2026', '88', '!', '@']:
                        candidates.append(p + suffix)
                        candidates.append(p.lower() + suffix)

        dedup_candidates = []
        seen = set()
        for c in candidates:
            if c not in seen:
                seen.add(c)
                dedup_candidates.append(c)

        start_time = time.time()
        found_pwd = None
        count = 0
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

        with open(input_path, "rb") as f_in:
            try:
                office_file = msoffcrypto.OfficeFile(f_in)
                if not office_file.is_encrypted():
                    return {
                        "found": False,
                        "password": None,
                        "output_path": None,
                        "attempts": 0,
                        "elapsed_seconds": 0.0,
                        "message": "该文档本身并未设置打开密码，无需破解。"
                    }

                for pwd in dedup_candidates:
                    count += 1
                    try:
                        office_file.load_key(password=pwd)
                        with open(output_path, "wb") as f_out:
                            office_file.decrypt(f_out)
                        found_pwd = pwd
                        break
                    except Exception:
                        continue
            except Exception as e:
                raise ValueError(f"无法解析该 Office 格式: {str(e)}")

        elapsed = round(time.time() - start_time, 2)

        if found_pwd is not None:
            return {
                "found": True,
                "password": found_pwd,
                "output_path": output_path,
                "attempts": count,
                "elapsed_seconds": elapsed,
                "message": f"成功破解密码: {found_pwd}，已自动导出免密文档"
            }
        else:
            return {
                "found": False,
                "password": None,
                "output_path": None,
                "attempts": count,
                "elapsed_seconds": elapsed,
                "message": f"已在本地尝试 {count} 组组合（耗时 {elapsed} 秒），未命中。请尝试输入已知密码，或提供包含线索的自定义字符。"
            }
