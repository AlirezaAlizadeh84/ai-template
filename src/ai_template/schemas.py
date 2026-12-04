from pydantic import BaseModel, EmailStr, ConfigDict
from datetime import datetime
from typing import Literal



class UserCreate(BaseModel):
    email: EmailStr
    password: str

class UserResponse(BaseModel):
    id: int
    email: EmailStr
    is_active: bool

    model_config = ConfigDict(from_attributes=True)

class UserLogin(BaseModel):
    email : EmailStr
    password : str

class ChatRequest(BaseModel):
    prompt : str
    temperature : float = 0.7
    model : str | None = None

class ChatResponse(BaseModel):
    response : str 
    model : str 
    prompt_tokens : int = 0
    completion_tokens : int = 0
    cost : float = 0.0

class Token(BaseModel):
    access_token : str 
    token_type : str

class ChatHistoryResponse(BaseModel):
    id : int
    prompt : str
    response : str
    model : str
    prompt_tokens : int = 0
    completion_tokens : int = 0
    cost : float = 0.0
    created_at : datetime

    model_config = ConfigDict(from_attributes=True)


class ChatUpdate(BaseModel):
    prompt : str

class ExtractRequest(BaseModel):
    text : str

class ExtractResponse(BaseModel):
    category : Literal["general","account","technical","billing"]
    sentiment : Literal["negative","neutral","positive"]
    urgency : Literal["low","medium","high"]
    summary : str
