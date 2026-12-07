from sqlalchemy import Column, String, Boolean, Text, Numeric, DateTime, ForeignKey, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
import uuid
from app.db.base import Base


class EnableBankingUserSettings(Base):
    """Credenziali Enable Banking per singolo utente.

    Ogni utente registra la propria applicazione su enablebanking.com e inserisce
    qui app ID e chiave privata (cifrata a riposo con Fernet, come i segreti TOTP).
    `enabled` è l'interruttore con cui l'utente attiva/disattiva il servizio.
    """
    __tablename__ = "enablebanking_user_settings"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True)
    enabled = Column(Boolean, nullable=False, default=False, server_default="false")
    app_id = Column(String(128), nullable=True)
    # Chiave privata PEM cifrata (token Fernet): mai esposta via API
    private_key_encrypted = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    user = relationship("User")


class BankConnection(Base):
    """Consento AIS verso una banca tramite Enable Banking (enablebanking.com).

    Una riga per connessione: stato del consenso, sessione Enable Banking e
    scadenze. I conti collegati sono in BankLinkedAccount."""
    __tablename__ = "bank_connections"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    name = Column(String, nullable=False)
    aspsp_name = Column(String, nullable=False)
    aspsp_country = Column(String(2), nullable=False)
    # State anti-CSRF della richiesta di autorizzazione (monouso: azzerato al callback)
    state = Column(String(64), nullable=True)
    session_id = Column(String(64), nullable=True)
    # "pending" (autorizzazione in corso) | "active" | "expired" | "error"
    status = Column(String(16), nullable=False, default="pending", server_default="pending")
    access_valid_until = Column(DateTime(timezone=True), nullable=True)
    last_sync_at = Column(DateTime(timezone=True), nullable=True)
    last_error = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User")
    linked_accounts = relationship(
        "BankLinkedAccount", back_populates="connection", cascade="all, delete-orphan"
    )


class BankLinkedAccount(Base):
    """Conto Enable Banking collegato a un conto Moneto esistente."""
    __tablename__ = "bank_linked_accounts"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    connection_id = Column(UUID(as_uuid=True), ForeignKey("bank_connections.id", ondelete="CASCADE"), nullable=False)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    account_id = Column(UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False)
    # `uid` cambia a ogni autorizzazione: l'identità stabile del conto è identification_hash
    eb_account_uid = Column(String(64), nullable=False)
    identification_hash = Column(Text, nullable=True)
    # True se il conto Moneto è stato creato dal collegamento (non scelto dall'utente)
    auto_created = Column(Boolean, nullable=False, default=False, server_default="false")
    iban = Column(String(34), nullable=True)
    account_name = Column(String, nullable=True)
    currency = Column(String(3), default="EUR")
    last_balance = Column(Numeric(12, 2), nullable=True)
    last_balance_at = Column(DateTime(timezone=True), nullable=True)
    # Ultima sync riuscita di questo conto: base della finestra della sync successiva
    last_sync_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    connection = relationship("BankConnection", back_populates="linked_accounts")
    account = relationship("Account")