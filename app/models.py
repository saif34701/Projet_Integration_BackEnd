from datetime import date, datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class UserRole(str, Enum):
    passenger = "passenger"
    driver = "driver"
    shuttle_driver = "shuttle_driver"
    admin = "admin"


class UserCreate(BaseModel):
    first_name: str = Field(min_length=2, max_length=80)
    last_name: str = Field(min_length=2, max_length=80)
    email: EmailStr
    phone: str = Field(min_length=8, max_length=20)
    password: str = Field(min_length=8, max_length=128)
    role: UserRole = UserRole.passenger

    @field_validator("first_name", "last_name", "phone")
    @classmethod
    def strip_value(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Ce champ est obligatoire")
        return value


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserProfile(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    first_name: str
    last_name: str
    email: EmailStr
    phone: str
    role: UserRole
    driver_status: str | None = None
    created_at: datetime


class ProfileUpdate(BaseModel):
    first_name: str = Field(min_length=2, max_length=80)
    last_name: str = Field(min_length=2, max_length=80)
    phone: str = Field(min_length=8, max_length=20)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserProfile


class StopCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    address: str = Field(min_length=2, max_length=250)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class Stop(StopCreate):
    id: str


class LineCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    code: str = Field(min_length=1, max_length=20)
    stop_ids: list[str] = Field(default_factory=list)


class Line(LineCreate):
    id: str


class ScheduleCreate(BaseModel):
    line_id: str
    departure_time: str = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    arrival_time: str = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    days: list[str] = Field(min_length=1)


class Schedule(ScheduleCreate):
    id: str


class VehicleCreate(BaseModel):
    registration: str = Field(min_length=2, max_length=20)
    model: str = Field(min_length=2, max_length=80)
    capacity: int = Field(ge=1, le=200)
    is_available: bool = True


class Vehicle(VehicleCreate):
    id: str


class ShuttleDriverCreate(BaseModel):
    first_name: str = Field(min_length=2, max_length=80)
    last_name: str = Field(min_length=2, max_length=80)
    phone: str = Field(min_length=8, max_length=20)
    license_number: str = Field(min_length=3, max_length=50)
    is_available: bool = True
    email: EmailStr | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)


class ShuttleDriver(BaseModel):
    id: str
    first_name: str
    last_name: str
    phone: str
    license_number: str
    is_available: bool = True
    email: EmailStr | None = None
    user_id: str | None = None


class AssignmentCreate(BaseModel):
    line_id: str
    vehicle_id: str
    driver_id: str
    start_date: date | None = None
    end_date: date | None = None


class Assignment(AssignmentCreate):
    id: str


class DriverApplication(BaseModel):
    id: str
    user_id: str
    driver_name: str
    driver_email: EmailStr
    driver_phone: str
    status: str
    submitted_at: datetime
    reviewed_at: datetime | None = None
    rejection_reason: str | None = None
    documents: list[dict] = []
    vehicle: dict


class DriverApplicationReview(BaseModel):
    status: str = Field(pattern="^(approved|rejected)$")
    rejection_reason: str | None = Field(default=None, max_length=500)


class DriverPublicProfile(BaseModel):
    id: str
    first_name: str
    last_name: str
    phone: str
    vehicle: dict


class DriverPreference(BaseModel):
    acceptance_mode: str = Field(pattern="^(manual|automatic)$")


class TripRequestCreate(BaseModel):
    driver_id: str
    origin: str = Field(min_length=2, max_length=200)
    destination: str = Field(min_length=2, max_length=200)
    scheduled_at: datetime
    estimated_duration_minutes: int = Field(ge=1, le=1440)


class TripRequest(TripRequestCreate):
    id: str
    passenger_id: str
    status: str
    created_at: datetime
    scheduled_at: datetime | None = None
    estimated_duration_minutes: int | None = None
    reviewed_at: datetime | None = None
    estimated_arrival_at: datetime | None = None
    payment_status: str = "unpaid"


class TripRequestReview(BaseModel):
    status: str = Field(pattern="^(accepted|rejected|cancelled|started|completed)$")
    estimated_arrival_at: datetime | None = None


class PaymentCreate(BaseModel):
    method: str = Field(pattern="^(card|cash)$")
    card_last4: str | None = Field(default=None, pattern=r"^\d{4}$")


class PaymentResponse(BaseModel):
    id: str
    trip_id: str
    status: str
    method: str
    amount: float
    created_at: datetime


class ReviewCreate(BaseModel):
    rating: int = Field(ge=1, le=5)
    comment: str = Field(min_length=2, max_length=1000)


class ReportCreate(BaseModel):
    reason: str = Field(min_length=2, max_length=500)
    type: str = Field(default="incident", pattern="^(incident|litige)$")
    reported_user_id: str | None = None
    reservation_id: str | None = None
    trip_id: str | None = None


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class StopUpdate(StopCreate):
    pass


class LineDetail(Line):
    stops: list[Stop] = []
    schedules: list[Schedule] = []


# --- Covoiturage : trajets publiés et réservations (Sprints 1 et 2) ---

class RideCreate(BaseModel):
    origin: str = Field(min_length=2, max_length=200)
    destination: str = Field(min_length=2, max_length=200)
    departure_at: datetime
    seats_total: int = Field(ge=1, le=8)
    price: float = Field(gt=0, le=500)
    ride_type: str = Field(default="ponctuel", pattern="^(ponctuel|regulier)$")
    recurrence_days: list[str] = Field(default_factory=list)
    acceptance_mode: str | None = Field(default=None, pattern="^(manual|automatic)$")

    @field_validator("origin", "destination")
    @classmethod
    def strip_place(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Ce champ est obligatoire")
        return value


class Ride(BaseModel):
    id: str
    driver_id: str
    driver_name: str = ""
    driver_rating: float = 0
    vehicle: dict | None = None
    origin: str
    destination: str
    departure_at: datetime
    seats_total: int
    seats_reserved: int = 0
    seats_available: int = 0
    pending_requests: int = 0
    price: float
    ride_type: str
    recurrence_days: list[str] = []
    acceptance_mode: str
    status: str
    created_at: datetime


class RideStatusUpdate(BaseModel):
    status: str = Field(pattern="^(arrived|completed)$")


class ReservationCreate(BaseModel):
    ride_id: str
    seats: int = Field(default=1, ge=1, le=8)


class ReservationUpdate(BaseModel):
    status: str | None = Field(default=None, pattern="^(confirmed|rejected|cancelled)$")
    seats: int | None = Field(default=None, ge=1, le=8)


class Reservation(BaseModel):
    id: str
    ride_id: str
    passenger_id: str
    passenger_name: str = ""
    passenger_phone: str = ""
    seats: int
    amount: float
    status: str
    payment_status: str = "unpaid"
    reviewed: bool = False
    created_at: datetime
    ride: dict | None = None


# --- Navettes en temps réel (Sprint 3) ---

class ServiceStart(BaseModel):
    assignment_id: str


class PositionCreate(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class IncidentCreate(BaseModel):
    type: str = Field(pattern="^(embouteillage|panne|retard|autre)$")
    description: str = Field(default="", max_length=500)
    delay_minutes: int = Field(ge=0, le=240)


class BoardingCreate(BaseModel):
    code: str = Field(min_length=10, max_length=2000)


class ReportUpdate(BaseModel):
    status: str = Field(pattern="^(open|closed)$")
    resolution: str | None = Field(default=None, max_length=500)
