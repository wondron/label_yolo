"""全部错误码，和带着错误码的异常。

任何一层都可以抛 AppError，app.core.exceptions 把它变成统一的响应：

    {"ok": false, "error": "<错误码>", "detail": "<给人看的说明>", "trace_id": "<追踪号>"}

detail 是写给使用页面的人看的，用中文，说清楚出了什么问题、该怎么办。
"""

from __future__ import annotations

ERROR_STATUS: dict[str, int] = {
    # 通用
    "BAD_REQUEST": 400,
    "LOGIN_REQUIRED": 401,
    "PASSWORD_WRONG": 401,
    "FORBIDDEN": 403,
    "NOT_FOUND": 404,
    "METHOD_NOT_ALLOWED": 405,
    "VALIDATION_ERROR": 422,
    "INTERNAL_ERROR": 500,
    "STORAGE_ERROR": 500,
    # 项目
    "PROJECT_NOT_FOUND": 404,
    "PROJECT_UNAVAILABLE": 503,
    "PROJECT_INVALID": 422,
    "PROJECT_PATH_INVALID": 422,
    # 服务器上的路径
    "PATH_INVALID": 422,
    "PATH_NOT_ALLOWED": 403,
    # 类别
    "CLASS_NOT_FOUND": 404,
    "CLASS_NAME_EXISTS": 409,
    "CLASS_IN_USE": 409,
    "CLASSES_FILE_INVALID": 409,
    # 上传
    "EMPTY_FILE": 400,
    "FILE_TOO_LARGE": 413,
    "UNSUPPORTED_FILE": 415,
    "INSUFFICIENT_STORAGE": 507,
    # 批次和图片
    "BATCH_NOT_FOUND": 404,
    "BATCH_BUSY": 409,
    "IMAGE_NOT_FOUND": 404,
    "IMAGE_NAME_EXISTS": 409,
    "IMAGE_UNREADABLE": 422,
    "VIDEO_UNREADABLE": 422,
    "TOO_MANY_FRAMES": 422,
    "FOLDER_NOT_FOUND": 404,
    "FOLDER_EMPTY": 422,
    # 标注文件
    "ANNOTATION_CONFLICT": 409,
    "LABEL_FILE_INVALID": 409,
    # 模型和自动标注
    "MODEL_NOT_FOUND": 404,
    "MODEL_INVALID": 422,
    "MODEL_RUNTIME_MISSING": 503,
    "NOTHING_TO_LABEL": 422,
    "CLASSES_NOT_MAPPED": 422,
    # 分类器
    "CLASSIFIER_NOT_FOUND": 404,
    "CLASSIFIER_EXISTS": 409,
    "CLASSIFIER_BUSY": 409,
    "CLASSIFIER_UNUSABLE": 409,
    "TOO_FEW_BOXES": 422,
    "TRAINER_UNAVAILABLE": 503,
    # 标注质检
    "NOTHING_TO_CHECK": 422,
    "CHECK_BUSY": 409,
    "CHECK_NOT_FOUND": 404,
    "CHECK_CONFLICT": 409,
    # 导出
    "MERGE_INVALID": 422,
    "EXPORT_EMPTY": 422,
    "EXPORT_NOT_FOUND": 404,
    # 后台任务
    "JOB_NOT_FOUND": 404,
}

# 框架自己抛的 HTTP 错误用哪个错误码
_CODE_BY_STATUS = {400: "BAD_REQUEST", 403: "FORBIDDEN", 404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}

INTERNAL_DETAIL = "服务内部出错，请查看后端日志"


class AppError(Exception):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.http_status = ERROR_STATUS[code]


def storage_error(exc: OSError) -> AppError:
    """磁盘满了、没有权限、移动硬盘被拔掉：看到原因的人自己就能处理。"""
    return AppError("STORAGE_ERROR", f"读写文件失败：{exc.strerror or type(exc).__name__}")


def code_for_status(status: int) -> str:
    return _CODE_BY_STATUS.get(status, "INTERNAL_ERROR" if status >= 500 else "BAD_REQUEST")
