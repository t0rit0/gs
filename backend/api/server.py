"""
Backend API Server - FastAPI Application

This API server references drhyper/api/server.py endpoint design
But uses database for persistence instead of in-memory management

Main endpoints:
- Patient management: POST/GET/PUT /api/patients
- Conversation management: POST /api/conversations
- Message handling: POST /api/conversations/{id}/chat
- Conversation history: GET /api/conversations/{id}
"""
from datetime import datetime

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy.orm import Session

# Database related
from backend.database.base import get_db
from backend.database.schemas import (
    ConversationResponse,
    ConversationUpdate,
    PatientCreate,
    PatientResponse,
    PatientUpdate,
    ReportApproval,
    ReportCreate,
    ReportResponse,
    ReportUpdate,
    SymptomRecordCreate,
    SymptomRecordResponse,
)
from backend.services.conversation_service import conversation_service

# Service layer
from backend.services.patient_service import patient_service

# Logging
from drhyper.utils.logging import get_logger

logger = get_logger("BackendAPI")

# ============================================
# FastAPI Application
# ============================================

app = FastAPI(
    title="Medical Assistant Backend API",
    description="Medical Assistant System Backend API - Integrates DrHyper conversation engine and database",
    version="2.0.0",
    docs_url="/docs",
    redoc_url="/redoc"
)


# ============================================
# Startup Event - Auto Initialize Database
# ============================================

@app.on_event("startup")
async def startup_event():
    """
    Initialize database on application startup

    This ensures all tables are created before handling any requests.
    Prevents 'no such table' errors on first run.
    """
    from backend.database.base import get_database_info, init_database

    logger.info("=" * 60)
    logger.info("Starting Medical Assistant Backend API")
    logger.info("=" * 60)

    logger.info("Initializing database on startup...")
    init_database()

    db_info = get_database_info()
    logger.info(f"Database: {db_info['url']}")
    logger.info(f"Tables: {', '.join(db_info['tables'])}")
    logger.info("Database initialized successfully")
    logger.info("=" * 60)

    # Initialize MessageHistoryService with agent reference
    # Will be wired to agent once agent is created (see get_main_agent)


@app.on_event("shutdown")
async def shutdown_event():
    """Close checkpointer connection on application shutdown."""
    from backend.services.checkpointer_factory import close_checkpointer
    await close_checkpointer()
    logger.info("Shutdown complete")

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Need to restrict in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ============================================
# Request/Response Models
# ============================================

class InitConversationRequest(BaseModel):
    """Create conversation request - Reference drHyper InitConversationRequest"""
    patient_id: str
    target: str = "Hypertension diagnosis"
    model_type: str = "DrHyper"


class InitConversationResponse(BaseModel):
    """Create conversation response"""
    conversation_id: str
    patient_id: str
    ai_message: str
    drhyper_state: dict


class ChatRequest(BaseModel):
    """Chat request - Reference drHyper ChatRequest"""
    message: str
    images: list[str] | None = None  # base64-encoded images


class ChatResponse(BaseModel):
    """Chat response - Reference drHyper ChatResponse"""
    ai_message: str
    accomplish: bool = False
    analysis_report: dict | None = None
    drhyper_state: dict


class EndConversationResponse(BaseModel):
    """End conversation response"""
    message: str
    final_state: dict


# ============================================
# Health Check
# ============================================

@app.get("/health", tags=["System"])
async def health_check():
    """Health check endpoint"""
    return {
        "status": "healthy",
        "service": "Medical Assistant Backend Service",
        "version": "2.0.0"
    }


# ============================================
# Patient Management API
# ============================================

@app.post("/api/patients", response_model=PatientResponse, tags=["Patients"])
async def create_patient(
    patient: PatientCreate,
    db: Session = Depends(get_db)
):
    """
    Create a new patient

    Corresponds to: Patient basic information management
    """
    try:
        db_patient = patient_service.create_patient(db, patient)
        logger.info(f"Created patient: {db_patient.patient_id}")
        return db_patient
    except Exception as e:
        logger.error(f"Failed to create patient: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/patients/{patient_id}", response_model=PatientResponse, tags=["Patients"])
async def get_patient(
    patient_id: str,
    db: Session = Depends(get_db)
):
    """Get patient information"""
    patient = patient_service.get_patient(db, patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    return patient


@app.get("/api/patients", response_model=list[PatientResponse], tags=["Patients"])
async def list_patients(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    search: str | None = Query(None),
    db: Session = Depends(get_db)
):
    """
    Get patient list (supports pagination and search)

    - skip: Number of records to skip
    - limit: Maximum number of records to return
    - search: Search by name (optional)
    """
    patients, total = patient_service.list_patients(db, skip, limit, search)
    return patients


@app.put("/api/patients/{patient_id}", response_model=PatientResponse, tags=["Patients"])
async def update_patient(
    patient_id: str,
    update_data: PatientUpdate,
    db: Session = Depends(get_db)
):
    """Update patient information"""
    patient = patient_service.update_patient(db, patient_id, update_data)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    return patient


@app.delete("/api/patients/{patient_id}", tags=["Patients"])
async def delete_patient(
    patient_id: str,
    db: Session = Depends(get_db)
):
    """
    Delete patient (cascades to related conversations and messages)

    Warning: This operation is irreversible!
    """
    success = patient_service.delete_patient(db, patient_id)
    if not success:
        raise HTTPException(status_code=404, detail="Patient not found")
    return {"message": "Patient deleted successfully"}


# ============================================
# Conversation Management API
# ============================================

@app.post(
    "/api/conversations",
    response_model=InitConversationResponse,
    tags=["Conversations"]
)
async def create_conversation(
    request: InitConversationRequest,
    db: Session = Depends(get_db)
):
    """
    Create a new conversation

    Reference: drhyper POST /init_conversation
    """
    try:
        conversation_id, ai_message, drhyper_state = conversation_service.create_conversation(
            db,
            request.patient_id,
            request.target,
            request.model_type
        )

        logger.info(f"Created conversation: {conversation_id}")

        return InitConversationResponse(
            conversation_id=conversation_id,
            patient_id=request.patient_id,
            ai_message=ai_message,
            drhyper_state=drhyper_state
        )

    except ValueError as e:
        logger.error(f"Value error in create_conversation: {e}")
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to create conversation: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post(
    "/api/conversations/{conversation_id}/chat",
    response_model=ChatResponse,
    tags=["Conversations"]
)
async def chat(
    conversation_id: str,
    request: ChatRequest,
    db: Session = Depends(get_db)
):
    """
    Send message and get AI response

    Reference: drhyper POST /chat

    Supports text messages and optional images (base64 encoded)
    """
    try:
        ai_response, accomplish, analysis_report, drhyper_state = conversation_service.process_message(
            db,
            conversation_id,
            request.message,
            request.images
        )

        logger.info(f"Processed message for conversation {conversation_id}")

        return ChatResponse(
            ai_message=ai_response,
            accomplish=accomplish,
            analysis_report=analysis_report,
            drhyper_state=drhyper_state
        )

    except ValueError as e:
        logger.error(f"Value error in chat: {e}")
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.exception(f"Failed to process chat: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post(
    "/api/conversations/{conversation_id}/end",
    response_model=EndConversationResponse,
    tags=["Conversations"]
)
async def end_conversation(
    conversation_id: str,
    db: Session = Depends(get_db)
):
    """
    End conversation

    Reference: drhyper POST /end_conversation
    """
    try:
        final_state = conversation_service.end_conversation(db, conversation_id)

        logger.info(f"Ended conversation {conversation_id}")

        return EndConversationResponse(
            message="Conversation ended successfully",
            final_state=final_state
        )

    except ValueError as e:
        logger.error(f"Value error in end_conversation: {e}")
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to end conversation: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get(
    "/api/conversations/{conversation_id}",
    response_model=ConversationResponse,
    tags=["Conversations"]
)
async def get_conversation(
    conversation_id: str,
    db: Session = Depends(get_db)
):
    """Get conversation information"""
    from backend.database.crud import conversation_crud

    conv = conversation_crud.get(db, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    return conv


@app.get(
    "/api/conversations/{conversation_id}/messages",
    tags=["Conversations"]
)
async def get_conversation_messages(
    conversation_id: str,
    db: Session = Depends(get_db)
):
    """Get all messages in a conversation (from checkpointer or messages table)"""
    from backend.database.crud import conversation_crud

    # Check if conversation exists first
    conv = conversation_crud.get(db, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    from backend.services.message_history import message_history_service
    messages = await message_history_service.get_messages(conversation_id)
    return messages


@app.get(
    "/api/patients/{patient_id}/conversations",
    response_model=list[ConversationResponse],
    tags=["Conversations"]
)
async def get_patient_conversations(
    patient_id: str,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db)
):
    """
    Get all conversations for a patient with message counts

    Supports pagination
    """
    from backend.database.crud import conversation_crud
    from backend.services.message_history import message_history_service

    conversations, total = conversation_crud.list_by_patient(
        db, patient_id, skip, limit
    )

    # Add message count to each conversation
    result = []
    for conv in conversations:
        msg_count = await message_history_service.get_message_count(conv.conversation_id)
  # noqa: E501
        conv_dict = {
            "conversation_id": conv.conversation_id,
            "patient_id": conv.patient_id,
            "target": conv.target,
            "model_type": conv.model_type,
            "status": conv.status,
            "created_at": conv.created_at.isoformat() if conv.created_at else None,
            "updated_at": conv.updated_at.isoformat() if conv.updated_at else None,
            "message_count": msg_count
        }
        result.append(conv_dict)

    return result


@app.delete(
    "/api/conversations/{conversation_id}",
    tags=["Conversations"]
)
async def delete_conversation(
    conversation_id: str,
    db: Session = Depends(get_db)
):
    """
    Delete conversation (cascades to messages and images)

    Warning: This operation is irreversible!
    """
    try:
        success = conversation_service.delete_conversation(db, conversation_id)
        if not success:
            raise HTTPException(status_code=404, detail="Conversation not found")
        return {"message": "Conversation deleted successfully"}
    except ValueError as e:
        logger.error(f"Value error in delete_conversation: {e}")
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to delete conversation: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ============================================
# MainAgent API (LangGraph-based)
# ============================================

# Initialize MainAgent singleton
_main_agent_instance = None


async def get_main_agent():
    """Get or create MainAgent singleton instance (async for SQLite checkpointer)"""
    global _main_agent_instance
    if _main_agent_instance is None:
        from backend.agents.main_agent import MainAgent
        _main_agent_instance = await MainAgent.create()
        logger.info("MainAgent singleton initialized")

        # Wire checkpointer to MessageHistoryService
        from backend.services.message_history import message_history_service
        message_history_service.set_checkpointer(_main_agent_instance.checkpointer)
        logger.info("MessageHistoryService wired to checkpointer")

    return _main_agent_instance


class AgentConversationRequest(BaseModel):
    """Create agent conversation request"""
    patient_id: str
    target: str = "Hypertension diagnosis"


class AgentConversationResponse(BaseModel):
    """Create agent conversation response"""
    conversation_id: str
    patient_id: str
    first_message: str | None = None


class AgentChatRequest(BaseModel):
    """Agent chat request"""
    message: str
    images: list[str] | None = None  # base64-encoded images (data URI format)


class AgentChatResponse(BaseModel):
    """Agent chat response"""
    ai_message: str
    accomplish: bool = False
    report: str | None = None
    has_pending_operations: bool = False


class AgentEndConversationResponse(BaseModel):
    """Agent end conversation response"""
    message: str
    has_pending_operations: bool = False
    pending_operations: list[dict] | None = None
    report: str | None = None


class ApproveOperationsRequest(BaseModel):
    """Approve pending operations request"""
    confirm: bool = True


class ApproveOperationsResponse(BaseModel):
    """Approve pending operations response"""
    success: bool
    message: str
    executed_count: int = 0
    error: str | None = None


@app.post(
    "/api/conversations/agent",
    response_model=AgentConversationResponse,
    tags=["MainAgent"]
)
async def create_agent_conversation(
    request: AgentConversationRequest,
    db: Session = Depends(get_db)
):
    """
    Create new conversation using MainAgent (LangGraph-based)

    Uses conversation_id as thread_id for LangGraph checkpointer.
    State is automatically persisted to checkpoint store.

    MainAgent replaces IntentRouter and provides:
    - Structured diagnostic data collection
    - Integration with EntityGraph
    - Sandbox-aware database queries via DataManagerCodeAgent
    """
    try:
        # Verify patient exists
        patient = patient_service.get_patient(db, request.patient_id)
        if not patient:
            raise HTTPException(status_code=404, detail=f"Patient {request.patient_id} not found")

        # Get MainAgent instance
        agent = await get_main_agent()

        # Generate unique conversation ID
        import uuid
        conversation_id = str(uuid.uuid4())

        # Start conversation via MainAgent
        first_message = await agent.astart_conversation(
            conversation_id=conversation_id,
            patient_id=request.patient_id,
            target=request.target
        )

        # Create database record
        import datetime

        from backend.database.crud import conversation_crud

        db_conv = conversation_crud.create(db, {
            "conversation_id": conversation_id,
            "patient_id": request.patient_id,
            "target": request.target,
            "model_type": "MainAgent",
            "created_at": datetime.datetime.now(datetime.UTC),
            "updated_at": datetime.datetime.now(datetime.UTC)
        })

        # First message is automatically saved by LangGraph checkpointer - no manual write needed

        logger.info(f"Created MainAgent conversation: {conversation_id}")

        return AgentConversationResponse(
            conversation_id=conversation_id,
            patient_id=request.patient_id,
            first_message=first_message
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to create agent conversation: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.post(
    "/api/conversations/{conversation_id}/agent-chat",
    response_model=AgentChatResponse,
    tags=["MainAgent"]
)
async def agent_chat(
    conversation_id: str,
    request: AgentChatRequest,
    db: Session = Depends(get_db)
):
    """
    Send message to MainAgent (supports optional image preprocessing)

    If images are included, they are analyzed by DrHyper's ImageAnalyzer
    before the enhanced text is passed to MainAgent.

    State is automatically loaded/saved via thread_id by checkpointer.
    No manual state management required for MainAgent.

    Returns AI response along with:
    - accomplish: Whether data collection is complete
    - report: Generated diagnostic report (if complete)
    - has_pending_operations: Whether there are pending DB changes
    """
    try:
        # Verify conversation exists
        from backend.database.crud import conversation_crud, message_crud
        from backend.database.schemas import MessageCreate
        from backend.services.image_preprocessor import image_preprocessor

        conv = conversation_crud.get(db, conversation_id)
        if not conv:
            raise HTTPException(status_code=404, detail=f"Conversation {conversation_id} not found")

        # Get MainAgent instance
        agent = await get_main_agent()

        # ---- Image preprocessing (if images provided) ----
        enhanced_message = request.message
        image_analysis_meta = {}
        saved_image_paths = []

        if request.images:
            # Determine tentative message_id for file naming
            existing_msg_count = message_crud.count_by_conversation(db, conversation_id)
            tentative_msg_id = existing_msg_count + 1

            result = await image_preprocessor.preprocess(
                images=request.images,
                user_message=request.message,
                conversation_id=conversation_id,
                message_id=tentative_msg_id
            )
            enhanced_message = result.enhanced_message
            saved_image_paths = result.saved_image_paths
            image_analysis_meta = result.image_analysis

        # Process message via MainAgent (only sees text)
        ai_message, accomplish, report = await agent.aprocess_message(
            conversation_id=conversation_id,
            user_message=enhanced_message
        )

        # Persist user message with image metadata to DB
        # (checkpointer stores the enhanced message separately in LangGraph state)
        if request.images:
            message_crud.create(db, MessageCreate(
                conversation_id=conversation_id,
                role="human",
                content=request.message,  # Store original message, not enhanced
                image_paths=saved_image_paths,
                message_metadata={
                    "image_analysis": image_analysis_meta,
                    "was_preprocessed": True,
                }
            ))

        # Check for pending operations
        has_pending = agent.has_pending_operations(conversation_id)

        # Update conversation status when diagnosis is complete
        if accomplish:
            from backend.database.crud import conversation_crud
            from backend.database.schemas import ConversationUpdate
            conversation_crud.update(db, conversation_id, ConversationUpdate(status="completed"))
            logger.info(f"Conversation {conversation_id} marked as completed")

        logger.info(f"Processed agent message for {conversation_id}, accomplish={accomplish}")

        return AgentChatResponse(
            ai_message=ai_message,
            accomplish=accomplish,
            report=report,
            has_pending_operations=has_pending
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to process agent chat: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.post(
    "/api/conversations/{conversation_id}/agent-end",
    response_model=AgentEndConversationResponse,
    tags=["MainAgent"]
)
async def end_agent_conversation(
    conversation_id: str,
    db: Session = Depends(get_db)
):
    """
    End MainAgent conversation

    Checks for pending database operations and provides summary.
    User should be prompted to approve pending operations separately.
    """
    try:
        # Verify conversation exists
        from backend.database.crud import conversation_crud
        conv = conversation_crud.get(db, conversation_id)
        if not conv:
            raise HTTPException(status_code=404, detail=f"Conversation {conversation_id} not found")

        # Get MainAgent instance
        agent = await get_main_agent()

        # End conversation and get final state
        message, has_pending, pending_ops, report = await agent.end_conversation(
            conversation_id=conversation_id
        )

        # Update conversation status in database
        from backend.database.crud import conversation_crud
        from backend.database.schemas import ConversationUpdate
        conversation_crud.update(db, conversation_id, ConversationUpdate(status="completed"))

        logger.info(f"Ended agent conversation {conversation_id}, has_pending={has_pending}")

        return AgentEndConversationResponse(
            message=message,
            has_pending_operations=has_pending,
            pending_operations=pending_ops,
            report=report
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to end agent conversation: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.get(
    "/api/conversations/{conversation_id}/pending-operations",
    tags=["MainAgent"]
)
async def get_pending_operations(
    conversation_id: str,
    db: Session = Depends(get_db)
):
    """
    Get pending database operations for a conversation

    Returns a list of operations that were recorded in the sandbox
    and are awaiting user approval.
    """
    try:
        # Verify conversation exists
        from backend.database.crud import conversation_crud
        conv = conversation_crud.get(db, conversation_id)
        if not conv:
            raise HTTPException(status_code=404, detail=f"Conversation {conversation_id} not found")

        # Get MainAgent instance
        agent = await get_main_agent()

        # Get pending operations
        pending_ops = agent.get_pending_operations(conversation_id)

        return {
            "conversation_id": conversation_id,
            "has_pending": len(pending_ops) > 0,
            "pending_operations": pending_ops,
            "count": len(pending_ops)
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get pending operations: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.post(
    "/api/conversations/{conversation_id}/approve-operations",
    response_model=ApproveOperationsResponse,
    tags=["MainAgent"]
)
async def approve_pending_operations(
    conversation_id: str,
    request: ApproveOperationsRequest,
    db: Session = Depends(get_db)
):
    """
    Approve and execute pending database operations

    This commits the sandbox operations to the actual database.
    Should be called after user reviews and confirms the pending changes.
    """
    try:
        # Verify conversation exists
        from backend.database.crud import conversation_crud
        conv = conversation_crud.get(db, conversation_id)
        if not conv:
            raise HTTPException(status_code=404, detail=f"Conversation {conversation_id} not found")

        if not request.confirm:
            return ApproveOperationsResponse(
                success=False,
                message="Approval cancelled by user",
                executed_count=0
            )

        # Get MainAgent instance
        agent = await get_main_agent()

        # Approve and execute pending operations
        result = agent.approve_and_execute_pending_operations(conversation_id)

        if result.get("success"):
            executed_count = result.get("executed_count", 0)
            logger.info(f"Approved and executed {executed_count} operations for {conversation_id}")

            return ApproveOperationsResponse(
                success=True,
                message=f"Successfully approved and executed {executed_count} database operation(s)",
                executed_count=executed_count
            )
        else:
            error = result.get("error", "Unknown error")
            logger.error(f"Failed to approve operations: {error}")

            return ApproveOperationsResponse(
                success=False,
                message="Failed to execute pending operations",
                executed_count=0,
                error=error
            )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to approve operations: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


# ============================================
# Medical Report API
# ============================================

@app.get(
    "/api/conversations/{conversation_id}/report",
    response_model=ReportResponse,
    tags=["Reports"]
)
async def get_conversation_report(
    conversation_id: str,
    db: Session = Depends(get_db)
):
    """
    Get the medical report for a conversation

    Returns the report if one has been generated for this conversation.
    """
    from backend.database.crud import conversation_crud, report_crud

    # Verify conversation exists
    conv = conversation_crud.get(db, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    report = report_crud.get_by_conversation(db, conversation_id)
    if not report:
        raise HTTPException(status_code=404, detail="No report found for this conversation")

    return report


@app.post(
    "/api/conversations/{conversation_id}/report",
    response_model=ReportResponse,
    tags=["Reports"]
)
async def create_conversation_report(
    conversation_id: str,
    report_data: ReportCreate,
    db: Session = Depends(get_db)
):
    """
    Create a medical report for a conversation

    This is typically called automatically when a report is generated,
    but can also be called manually if needed.
    """
    from backend.database.crud import conversation_crud, report_crud

    # Verify conversation exists
    conv = conversation_crud.get(db, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    # Check if report already exists
    existing = report_crud.get_by_conversation(db, conversation_id)
    if existing:
        raise HTTPException(status_code=400, detail="Report already exists for this conversation")

    # Create report
    report = report_crud.create(db, report_data)

    # Update conversation report_status
    conversation_crud.update(db, conversation_id, ConversationUpdate(report_status='generated'))

    logger.info(f"Created report {report.report_id} for conversation {conversation_id}")

    return report


@app.post(
    "/api/conversations/{conversation_id}/approve-report",
    tags=["Reports"]
)
async def approve_conversation_report(
    conversation_id: str,
    approval: ReportApproval,
    db: Session = Depends(get_db)
):
    """
    Approve or reject a medical report

    After approval, the report is stored permanently and can be used
    for future consultation context.

    Args:
        approved: True to approve, False to reject
        notes: Optional notes about the approval/rejection
    """
    from backend.database.crud import conversation_crud, report_crud

    # Verify conversation exists
    conv = conversation_crud.get(db, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    # Get report
    report = report_crud.get_by_conversation(db, conversation_id)
    if not report:
        raise HTTPException(status_code=404, detail="No report found for this conversation")

    if report.status != "pending":
        raise HTTPException(status_code=400, detail=f"Report already {report.status}")

    # Approve or reject
    updated_report = report_crud.approve(db, report.report_id, approval)

    # Update conversation report_status
    new_status = "approved" if approval.approved else "rejected"
    conversation_crud.update(db, conversation_id, ConversationUpdate(report_status=new_status))

    logger.info(f"Report {report.report_id} {new_status} for conversation {conversation_id}")

    # If approved, extract medications and create pending MedicationCards
    pending_medications = []
    if approval.approved and updated_report.full_report:
        try:
            from backend.services.report_medicine_service import ReportMedicineService
            med_service = ReportMedicineService(db)
            medications = med_service.parse_medications_from_report(updated_report.full_report)
            if medications:
                pending_cards = med_service.create_pending_medications(
                    patient_id=updated_report.patient_id,
                    conversation_id=conversation_id,
                    report_id=updated_report.report_id,
                    medications=medications,
                )
                pending_medications = [card.to_dict() for card in pending_cards]
                logger.info(
                    f"Created {len(pending_medications)} pending medication cards "
                    f"from report {updated_report.report_id}"
                )
        except Exception as e:
            logger.error(f"Failed to create pending medications from report: {e}", exc_info=True)

    # Return report with pending medications
    response = updated_report.to_dict()
    if pending_medications:
        response["pending_medications"] = pending_medications

    return response


@app.get(
    "/api/patients/{patient_id}/reports",
    response_model=list[ReportResponse],
    tags=["Reports"]
)
async def get_patient_reports(
    patient_id: str,
    limit: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db)
):
    """
    Get all medical reports for a patient

    Returns reports ordered by creation date (newest first).
    """
    from backend.database.crud import patient_crud, report_crud

    # Verify patient exists
    patient = patient_crud.get(db, patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")

    reports, total = report_crud.list_by_patient(db, patient_id, limit=limit)
    return reports


@app.get(
    "/api/reports/{report_id}",
    response_model=ReportResponse,
    tags=["Reports"]
)
async def get_report(
    report_id: str,
    db: Session = Depends(get_db)
):
    """Get a specific medical report by ID"""
    from backend.database.crud import report_crud

    report = report_crud.get(db, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")

    return report


@app.put(
    "/api/reports/{report_id}",
    response_model=ReportResponse,
    tags=["Reports"]
)
async def update_report(
    report_id: str,
    update_data: ReportUpdate,
    db: Session = Depends(get_db)
):
    """
    Update report content

    Can only update reports that are in 'pending' status.
    """
    from backend.database.crud import report_crud

    report = report_crud.get(db, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")

    if report.status != "pending":
        raise HTTPException(status_code=400, detail="Can only update pending reports")

    updated_report = report_crud.update(db, report_id, update_data)
    logger.info(f"Updated report {report_id}")

    return updated_report


@app.delete(
    "/api/reports/{report_id}",
    tags=["Reports"]
)
async def delete_report(
    report_id: str,
    db: Session = Depends(get_db)
):
    """
    Delete a medical report

    Warning: This operation is irreversible!
    """
    from backend.database.crud import report_crud

    success = report_crud.delete(db, report_id)
    if not success:
        raise HTTPException(status_code=404, detail="Report not found")

    logger.info(f"Deleted report {report_id}")
    return {"message": "Report deleted successfully"}


# ============================================
# Health Metrics Endpoints (Week 7 - Long-term Management)
# ============================================

from backend.api.schemas import (
    MetricRecordCreate,
    MetricRecordResponse,
    MetricTrendResponse,
)
from backend.services.metric_crud import MetricCRUD
from backend.services.trend_analysis_service import TrendAnalysisService


@app.post("/api/patients/{patient_id}/metrics", response_model=MetricRecordResponse, status_code=201)
def create_metric_record(
    patient_id: str,
    record: MetricRecordCreate,
    db: Session = Depends(get_db)
):
    """
    Create a new health metric record
    
    - **patient_id**: Patient identifier
    - **metric_name**: Name of metric (e.g., "Blood Pressure")
    - **value**: Metric value (number or string like "145/92")
    - **measured_at**: When measurement was taken
    - **source**: Data source ("manual", "wearable", "clinical")
    """
    # Verify patient exists
    from backend.database.crud import patient_crud
    patient = patient_crud.get(db, patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")

    try:
        new_record = MetricCRUD.create_record(
            db=db,
            patient_id=patient_id,
            metric_name=record.metric_name,
            value=record.value,
            measured_at=record.measured_at or datetime.now(),
            unit=record.unit,
            source=record.source,
            context=record.context,
            component_1_name=record.component_1_name,
            component_1_value=record.component_1_value,
            component_2_name=record.component_2_name,
            component_2_value=record.component_2_value
        )

        # Trigger background preset generation for new/custom metrics
        try:
            from backend.services.preset_generation_service import (
                get_preset_generation_service,
            )
            get_preset_generation_service().trigger_generation(
                patient_id=patient_id, metric_name=record.metric_name
            )
        except Exception:
            pass  # Non-fatal — background generation failure should not block the response

        return new_record
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/patients/{patient_id}/metrics", response_model=list[MetricRecordResponse])
def get_metric_records(
    patient_id: str,
    metric_name: str | None = Query(None, description="Filter by metric name"),
    limit: int = Query(100, ge=1, le=1000, description="Maximum records to return"),
    db: Session = Depends(get_db)
):
    """
    Get health metric records with filters
    
    - **patient_id**: Patient identifier
    - **metric_name**: Optional filter by metric name
    - **limit**: Maximum records (1-1000)
    """
    # Verify patient exists
    from backend.database.crud import patient_crud
    patient = patient_crud.get(db, patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")

    records = MetricCRUD.get_records(
        db=db,
        patient_id=patient_id,
        metric_name=metric_name,
        limit=limit
    )

    # Convert ORM models to dict to ensure component fields are included
    return [record.to_dict() for record in records]


@app.get("/api/patients/{patient_id}/metrics/latest/{metric_name}", response_model=MetricRecordResponse)
def get_latest_metric(
    patient_id: str,
    metric_name: str,
    db: Session = Depends(get_db)
):
    """
    Get the most recent record for a specific metric
    
    - **patient_id**: Patient identifier
    - **metric_name**: Name of metric to retrieve
    """
    # Verify patient exists
    from backend.database.crud import patient_crud
    patient = patient_crud.get(db, patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")

    record = MetricCRUD.get_latest_record(
        db=db,
        patient_id=patient_id,
        metric_name=metric_name
    )

    if not record:
        raise HTTPException(status_code=404, detail=f"No records found for {metric_name}")

    # Convert ORM model to dict to ensure component fields are included
    return record.to_dict()


@app.get("/api/patients/{patient_id}/metrics/trend/{metric_name}", response_model=MetricTrendResponse)
def get_metric_trend(
    patient_id: str,
    metric_name: str,
    days: int = Query(30, ge=1, le=365, description="Number of days to analyze"),
    db: Session = Depends(get_db)
):
    """
    Get trend analysis for a specific metric
    
    - **patient_id**: Patient identifier
    - **metric_name**: Name of metric to analyze
    - **days**: Analysis window (1-365 days)
    
    Returns:
    - **trend**: direction (increasing/decreasing/stable) and slope
    - **statistics**: average, min, max, variability
    - **status**: "insufficient_data" if not enough data points
    """
    # Verify patient exists
    from backend.database.crud import patient_crud
    patient = patient_crud.get(db, patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")

    trend_service = TrendAnalysisService(db)

    analysis = trend_service.analyze_trend(
        patient_id=patient_id,
        metric_name=metric_name,
        days=days
    )

    if not analysis:
        raise HTTPException(status_code=404, detail="No data available for trend analysis")

    return analysis


# ============================================
# Symptom Management Endpoints
# ============================================

@app.get("/api/patients/{patient_id}/symptoms", response_model=list[SymptomRecordResponse])
async def get_patient_symptoms(
    patient_id: str,
    start_time: str | None = Query(None, description="Start time (ISO format)"),
    end_time: str | None = Query(None, description="End time (ISO format)"),
    status: str | None = Query(None, description="Filter by status (active/resolved/chronic)"),
    db: Session = Depends(get_db)
):
    """
    Get patient symptom records

    - **patient_id**: Patient identifier
    - **start_time**: Filter by start time (ISO format, optional)
    - **end_time**: Filter by end time (ISO format, optional)
    - **status**: Filter by status (active/resolved/chronic, optional)

    Returns:
    - List of symptom records sorted by timestamp (newest first)
    """
    from datetime import datetime

    from backend.database.crud import PatientCRUD

    # Verify patient exists
    patient = PatientCRUD.get(db, patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")

    # Parse time parameters
    start_dt = datetime.fromisoformat(start_time) if start_time else None
    end_dt = datetime.fromisoformat(end_time) if end_time else None

    symptoms = PatientCRUD.get_symptoms(
        db, patient_id,
        start_time=start_dt,
        end_time=end_dt,
        status=status
    )

    return symptoms


@app.post("/api/patients/{patient_id}/symptoms", response_model=SymptomRecordResponse)
async def add_patient_symptom(
    patient_id: str,
    symptom_data: SymptomRecordCreate,
    db: Session = Depends(get_db)
):
    """
    Add a symptom record to patient

    - **patient_id**: Patient identifier
    - **symptom**: Symptom name
    - **description**: Symptom description (optional)
    - **status**: Status (active/resolved/chronic), default: active
    - **source**: Source (conversation/manual), default: manual

    Returns:
    - Created symptom record
    """
    from backend.database.crud import PatientCRUD

    # Verify patient exists
    patient = PatientCRUD.get(db, patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")

    # Add symptom
    updated_patient = PatientCRUD.add_symptom(
        db,
        patient_id=patient_id,
        symptom=symptom_data.symptom,
        description=symptom_data.description,
        status=symptom_data.status,
        source=symptom_data.source
    )

    # Return the newly added symptom
    if not updated_patient or not updated_patient.symptoms:
        raise HTTPException(status_code=500, detail="Failed to add symptom")

    return updated_patient.symptoms[-1]


@app.put("/api/patients/{patient_id}/symptoms/{symptom_name}/status")
async def update_symptom_status(
    patient_id: str,
    symptom_name: str,
    status_data: dict,
    db: Session = Depends(get_db)
):
    """
    Update status of a specific symptom

    - **patient_id**: Patient identifier
    - **symptom_name**: Symptom name to update
    - **status**: New status (active/resolved/chronic)

    Returns:
    - Success message
    """
    from backend.database.crud import PatientCRUD

    # Verify patient exists
    patient = PatientCRUD.get(db, patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")

    new_status = status_data.get("status")
    if not new_status or new_status not in ["active", "resolved", "chronic"]:
        raise HTTPException(
            status_code=400,
            detail="Invalid status. Must be one of: active, resolved, chronic"
        )

    updated_patient = PatientCRUD.update_symptom_status(
        db, patient_id, symptom_name, new_status
    )

    if not updated_patient:
        raise HTTPException(status_code=500, detail="Failed to update symptom status")

    return {"message": f"Updated symptom '{symptom_name}' to '{new_status}'"}


# ============================================
# Startup Instructions
# ============================================

if __name__ == "__main__":
    import uvicorn

    logger.info("Starting Medical Assistant Backend API service...")

    uvicorn.run(
        app,
        host="0.0.0.0",
        port=8000,
        log_level="info"
    )


# ============================================
# Medication Management Endpoints
# ============================================

from backend.api.medication_api import medication_router, schedule_router

app.include_router(medication_router)
app.include_router(schedule_router)
