from fastapi import HTTPException

def ok(data=None, msg="success"):
    return {"status": "success", "message": msg, "data": data}

def fail(msg: str, code: int = 400):
    raise HTTPException(
        status_code=code,
        detail={"status": "error", "message": msg, "data": None}
    )
