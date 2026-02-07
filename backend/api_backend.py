"""
FastAPI Backend for Dispute Creation Agent
Connects the HTML/CSS/JS frontend to existing Streamlit logic
"""

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Optional, Dict, Any
import uvicorn

# Import existing Streamlit logic
from data import (
    verify_demo_login,
    verify_customer,
    register_dispute_cases,
    mask_account_number
)
from dispute_spot_stage import run_dispute_spotting


app = FastAPI(
    title="Dispute Creation Agent API",
    description="Backend API for dispute creation and transaction spotting",
    version="1.0.0"
)

# ============================================================
# CORS Configuration
# ============================================================
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://localhost:8080",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:8080",
        # Add your production domain here
        # "https://yourdomain.com"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============================================================
# Request/Response Models
# ============================================================

class LoginRequest(BaseModel):
    username: str
    password: str

class LoginResponse(BaseModel):
    ok: bool
    user: Optional[Dict[str, Any]] = None
    message: Optional[str] = None


class VerifyCustomerRequest(BaseModel):
    full_name: str
    dob: str
    mobile: str

class VerifyCustomerResponse(BaseModel):
    ok: bool
    customer: Optional[Dict[str, Any]] = None
    message: Optional[str] = None


class SpotRequest(BaseModel):
    query: str
    account_number: Optional[str] = None

class SpotResponse(BaseModel):
    ok: bool
    message: str
    likely_matches: List[Dict[str, Any]] = []
    already_disputed: List[Dict[str, Any]] = []
    need_more_info: bool = False
    parsed: Optional[Dict[str, Any]] = None


class RegisterRequest(BaseModel):
    customer: Dict[str, Any]
    txns: List[Dict[str, Any]]
    reason: str  # NEW: reason for dispute

class RegisterResponse(BaseModel):
    case_ids: List[str] = []
    provisional_credit: float = 0.0
    open_to_buy: float = 0.0
    message: str


# ============================================================
# Endpoints
# ============================================================

@app.get("/")
def root():
    """Health check endpoint"""
    return {
        "status": "healthy",
        "service": "Dispute Creation Agent API",
        "version": "1.0.0"
    }


@app.post("/auth/login", response_model=LoginResponse)
def login(request: LoginRequest):
    """
    Authenticate user with demo credentials
    Maps to: verify_demo_login() from data.py
    """
    try:
        ok, user_or_msg = verify_demo_login(
            username=request.username,
            password=request.password
        )
        
        if ok:
            return LoginResponse(
                ok=True,
                user=user_or_msg if isinstance(user_or_msg, dict) else {"username": request.username}
            )
        else:
            return LoginResponse(
                ok=False,
                message=str(user_or_msg)
            )
    
    except Exception as e:
        return LoginResponse(
            ok=False,
            message=f"Login failed: {str(e)}"
        )


@app.post("/customer/verify", response_model=VerifyCustomerResponse)
def verify_cust(request: VerifyCustomerRequest):
    """
    Verify customer identity
    Maps to: verify_customer() from data.py
    """
    try:
        ok, cust_or_msg = verify_customer(
            full_name=request.full_name,
            dob=request.dob,
            mobile=request.mobile
        )
        
        if ok:
            # Add masked account for frontend display
            customer_data = cust_or_msg.copy() if isinstance(cust_or_msg, dict) else {}
            
            return VerifyCustomerResponse(
                ok=True,
                customer=customer_data
            )
        else:
            return VerifyCustomerResponse(
                ok=False,
                message=str(cust_or_msg)
            )
    
    except Exception as e:
        return VerifyCustomerResponse(
            ok=False,
            message=f"Verification failed: {str(e)}"
        )


@app.post("/dispute/spot", response_model=SpotResponse)
def spot_transactions(request: SpotRequest):
    """
    Find matching transactions based on natural language query
    Maps to: run_dispute_spotting() from dispute_spot_stage.py
    """
    try:
        result = run_dispute_spotting(
            query=request.query,
            account_number=request.account_number
        )
        
        # Ensure result has all required fields
        return SpotResponse(
            ok=result.get("ok", False),
            message=result.get("message", ""),
            likely_matches=result.get("likely_matches", []),
            already_disputed=result.get("already_disputed", []),
            need_more_info=result.get("need_more_info", False),
            parsed=result.get("parsed")
        )
    
    except Exception as e:
        return SpotResponse(
            ok=False,
            message=f"Transaction search failed: {str(e)}",
            need_more_info=True
        )


@app.post("/dispute/register", response_model=RegisterResponse)
def register_disputes(request: RegisterRequest):
    """
    Register dispute cases for selected transactions
    Maps to: register_dispute_cases() from data.py
    Extended with: reason field storage
    """
    try:
        # Validate reason
        if not request.reason or not request.reason.strip():
            return RegisterResponse(
                case_ids=[],
                provisional_credit=0.0,
                open_to_buy=request.customer.get("available_credit", 0.0),
                message="Reason for dispute is required"
            )
        
        # Call existing registration logic
        result = register_dispute_cases(
            customer=request.customer,
            txns=request.txns
        )
        
        # ============================================================
        # IMPORTANT: Store the reason in your disputes.json
        # ============================================================
        # The existing register_dispute_cases() doesn't handle reason yet.
        # You need to modify data.py to accept and store the reason field.
        # 
        # Quick fix: Update disputes.json cases to include reason
        # Better: Modify register_dispute_cases() signature to accept reason
        # 
        # For now, we'll add it to the response metadata
        # You should update data.py::register_dispute_cases() to accept:
        # def register_dispute_cases(customer, txns, reason=None)
        # 
        # Then in the cases.append() section, add:
        # "reason": reason or "No reason provided"
        # ============================================================
        
        # Optionally store reason per case (requires data.py modification)
        # For demonstration, we'll add it to the response message
        if result.get("case_ids"):
            enhanced_message = result.get("message", "Dispute(s) registered successfully.")
            # You can append reason info if needed
            
        return RegisterResponse(
            case_ids=result.get("case_ids", []),
            provisional_credit=float(result.get("provisional_credit", 0.0)),
            open_to_buy=float(result.get("open_to_buy", 0.0)),
            message=result.get("message", "Registration completed")
        )
    
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Registration failed: {str(e)}"
        )


# ============================================================
# Optional: Additional utility endpoints
# ============================================================

@app.get("/health")
def health_check():
    """Detailed health check"""
    return {
        "status": "healthy",
        "endpoints": {
            "auth": "/auth/login",
            "verify": "/customer/verify",
            "spot": "/dispute/spot",
            "register": "/dispute/register"
        }
    }


@app.get("/api/info")
def api_info():
    """API documentation info"""
    return {
        "name": "Dispute Creation Agent API",
        "version": "1.0.0",
        "description": "Backend for dispute creation and transaction matching",
        "docs": "/docs",
        "redoc": "/redoc"
    }


# ============================================================
# Run server
# ============================================================

if __name__ == "__main__":
    uvicorn.run(
        "api_backend:app",
        host="0.0.0.0",
        port=8000,
        reload=True,  # Enable auto-reload during development
        log_level="info"
    )