# =============================
# Edit Router - قبل النشر
# =============================
# هذا الملف يوجه الطلبات إلى handlers المناسبة حسب flow_type
# كل flow type له handlers منفصلة تماماً
# =============================

from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import ContextTypes, ConversationHandler
import logging

logger = logging.getLogger(__name__)

# استيراد handlers منفصلة — كل module محمي باستقلالية تامة
# فشل import أي module لا يؤثر على بقية الـ modules

try:
    from .new_consult_edit import (
        handle_new_consult_edit_field_selection,
        handle_new_consult_edit_field_input,
    )
except ImportError as e:
    logger.error(f"❌ Cannot import new_consult_edit: {e}")
    handle_new_consult_edit_field_selection = None
    handle_new_consult_edit_field_input = None

try:
    from .followup_edit import (
        handle_followup_edit_field_selection,
        handle_followup_edit_field_input,
    )
except ImportError as e:
    logger.error(f"❌ Cannot import followup_edit: {e}")
    handle_followup_edit_field_selection = None
    handle_followup_edit_field_input = None

try:
    from .periodic_followup_edit import (
        handle_periodic_followup_edit_field_selection,
        handle_periodic_followup_edit_field_input,
    )
except ImportError as e:
    logger.error(f"❌ Cannot import periodic_followup_edit: {e}")
    handle_periodic_followup_edit_field_selection = None
    handle_periodic_followup_edit_field_input = None

try:
    from .inpatient_followup_edit import (
        handle_inpatient_followup_edit_field_selection,
        handle_inpatient_followup_edit_field_input,
    )
except ImportError as e:
    logger.error(f"❌ Cannot import inpatient_followup_edit: {e}")
    handle_inpatient_followup_edit_field_selection = None
    handle_inpatient_followup_edit_field_input = None

try:
    from .emergency_edit import (
        handle_emergency_edit_field_selection,
        handle_emergency_edit_field_input,
    )
except ImportError as e:
    logger.error(f"❌ Cannot import emergency_edit: {e}")
    handle_emergency_edit_field_selection = None
    handle_emergency_edit_field_input = None

try:
    from .surgery_consult_edit import (
        handle_surgery_consult_edit_field_selection,
        handle_surgery_consult_edit_field_input,
    )
except ImportError as e:
    logger.error(f"❌ Cannot import surgery_consult_edit: {e}")
    handle_surgery_consult_edit_field_selection = None
    handle_surgery_consult_edit_field_input = None

try:
    from .operation_edit import (
        handle_operation_edit_field_selection,
        handle_operation_edit_field_input,
    )
except ImportError as e:
    logger.error(f"❌ Cannot import operation_edit: {e}")
    handle_operation_edit_field_selection = None
    handle_operation_edit_field_input = None

try:
    from .final_consult_edit import (
        handle_final_consult_edit_field_selection,
        handle_final_consult_edit_field_input,
    )
except ImportError as e:
    logger.error(f"❌ Cannot import final_consult_edit: {e}")
    handle_final_consult_edit_field_selection = None
    handle_final_consult_edit_field_input = None

try:
    from .admission_edit import (
        handle_admission_edit_field_selection,
        handle_admission_edit_field_input,
    )
except ImportError as e:
    logger.error(f"❌ Cannot import admission_edit: {e}")
    handle_admission_edit_field_selection = None
    handle_admission_edit_field_input = None

try:
    from .discharge_edit import (
        handle_discharge_edit_field_selection,
        handle_discharge_edit_field_input,
    )
except ImportError as e:
    logger.error(f"❌ Cannot import discharge_edit: {e}")
    handle_discharge_edit_field_selection = None
    handle_discharge_edit_field_input = None

try:
    from .radiology_edit import (
        handle_radiology_edit_field_selection,
        handle_radiology_edit_field_input,
    )
except ImportError as e:
    logger.error(f"❌ Cannot import radiology_edit: {e}")
    handle_radiology_edit_field_selection = None
    handle_radiology_edit_field_input = None

try:
    from .appointment_reschedule_edit import (
        handle_appointment_reschedule_edit_field_selection,
        handle_appointment_reschedule_edit_field_input,
    )
except ImportError as e:
    logger.error(f"❌ Cannot import appointment_reschedule_edit: {e}")
    handle_appointment_reschedule_edit_field_selection = None
    handle_appointment_reschedule_edit_field_input = None

try:
    from .rehab_physical_edit import (
        handle_rehab_physical_edit_field_selection,
        handle_rehab_physical_edit_field_input,
    )
except ImportError as e:
    logger.error(f"❌ Cannot import rehab_physical_edit: {e}")
    handle_rehab_physical_edit_field_selection = None
    handle_rehab_physical_edit_field_input = None

try:
    from .rehab_device_edit import (
        handle_rehab_device_edit_field_selection,
        handle_rehab_device_edit_field_input,
    )
except ImportError as e:
    logger.error(f"❌ Cannot import rehab_device_edit: {e}")
    handle_rehab_device_edit_field_selection = None
    handle_rehab_device_edit_field_input = None

try:
    from .radiation_therapy_edit import (
        handle_radiation_therapy_edit_field_selection,
        handle_radiation_therapy_edit_field_input,
    )
except ImportError as e:
    logger.error(f"❌ Cannot import radiation_therapy_edit: {e}")
    handle_radiation_therapy_edit_field_selection = None
    handle_radiation_therapy_edit_field_input = None

try:
    from .treatment_and_endoscopy_edit import (
        handle_treatment_endoscopy_edit_field_selection,
        handle_treatment_endoscopy_edit_field_input,
        TREATMENT_AND_ENDOSCOPY_FLOWS,
    )
except ImportError as e:
    logger.error(f"❌ Cannot import treatment_and_endoscopy_edit: {e}")
    handle_treatment_endoscopy_edit_field_selection = None
    handle_treatment_endoscopy_edit_field_input = None
    TREATMENT_AND_ENDOSCOPY_FLOWS = set()


# =============================
# Field Selection Router
# =============================

async def route_edit_field_selection(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    ✅ Router لتوجيه اختيار الحقل للتعديل إلى handler المناسب
    كل flow type له handler منفصل تماماً
    """
    try:
        query = update.callback_query
        if not query:
            return ConversationHandler.END
        
        # استخراج flow_type من callback_data
        # Format: "edit_field:flow_type:field_key"
        parts = query.data.split(":")
        if len(parts) < 3:
            await query.edit_message_text("❌ خطأ في البيانات")
            return ConversationHandler.END
        
        flow_type = parts[1]
        field_key = parts[2] if len(parts) > 2 else ""

        logger.info(f"🔀 [ROUTER] route_edit_field_selection: flow_type={flow_type}, field_key={field_key}")

        # ✅ اعتراض مشترك لحقل المترجم — يُعالَج بنفس الطريقة لجميع المسارات
        if field_key == "translator_name":
            try:
                from bot.handlers.user.user_reports_add_new_system.edit_handlers.draft.handlers import _render_draft_edit_translator_selection
                context.user_data['_translator_edit_return'] = 'summary'
                context.user_data['_conversation_state'] = "EDIT_DRAFT_TRANSLATOR"
                return await _render_draft_edit_translator_selection(query, context)
            except Exception as e:
                logger.error(f"❌ [ROUTER] خطأ في عرض قائمة المترجمين: {e}", exc_info=True)
                await query.edit_message_text("❌ حدث خطأ أثناء تحميل قائمة المترجمين")
                return ConversationHandler.END

        # ✅ اعتراض مشترك لحقل 'حالة التقرير الطبي' — ليس نصاً حراً واحداً،
        # بل نفس بوابة "هل يوجد تقرير طبي؟" الثلاثية الأصلية (medrep:yes/
        # pending/no) بكل تفرعاتها (رفع ملفات / عدد الفحوصات المنتظرة /
        # سبب عدم الوجود). كان هذا الاعتراض يقفز مباشرة لطلب "السبب" بلا
        # شرط، حتى لو كانت الحالة الفعلية المُختارة "✅ يوجد" أو "🟡 لم يجهز
        # بعد" — يعرض زراً مضلِّلاً ولا يتيح تغيير الحالة نفسها، فقط نصاً
        # لا معنى له خارج حالة "❌ لا يوجد". الآن يعيد فتح البوابة الأصلية
        # بنفس الأزرار الثلاثة، وأي اختيار يشغّل نفس تفرعه الأصلي بالضبط
        # (handle_medical_report_choice، مسجَّل أصلاً لحالة MEDICAL_REPORT_ASK).
        if field_key == "no_paper_report_reason":
            from bot.handlers.user.user_reports_add_new_system.flows.shared import (
                build_medical_report_gate_keyboard, build_medical_report_gate_text,
            )
            data = context.user_data.setdefault("report_tmp", {})
            data["_pending_translator_flow"] = flow_type
            context.user_data["_medical_report_edit_return"] = True
            keyboard = build_medical_report_gate_keyboard(back_callback=f"back_to_edit_fields:{flow_type}")
            await query.edit_message_text(
                build_medical_report_gate_text(flow_type),
                reply_markup=keyboard,
                parse_mode="Markdown",
            )
            context.user_data["_conversation_state"] = "MEDICAL_REPORT_ASK"
            return "MEDICAL_REPORT_ASK"

        # ✅ اعتراض مشترك لحقل 'الإجراءات التي تمت أثناء المنظار' — مخزَّن
        # كـ JSON (اختيار متعدد + "أخرى")، وكان غائباً تماماً من سجل الحقول
        # فلا يظهر إطلاقاً في التعديل قبل النشر. الآن يعيد فتح نفس شاشة
        # الاختيار المتعدد الأصلية (endo_proc:*) بعلامات ✅/☐ محسوبة من
        # القيمة الحالية، بدل نص خام أو غياب تام.
        if field_key == "endoscopy_procedures":
            from bot.handlers.user.user_reports_add_new_system.flows.endoscopy import (
                _show_procedures, _PROC_LABEL,
            )
            from bot.handlers.user.user_reports_add_new_system.states import ENDOSCOPY_PROCEDURES
            import json as _json
            data = context.user_data.setdefault("report_tmp", {})
            data["current_flow"] = flow_type
            label_to_code = {label: code for code, label in _PROC_LABEL.items()}
            selected_codes = []
            raw = data.get("endoscopy_procedures")
            if raw:
                try:
                    parsed = _json.loads(raw) if isinstance(raw, str) else raw
                    if isinstance(parsed, dict):
                        selected_codes = [label_to_code[l] for l in (parsed.get("list") or []) if l in label_to_code]
                        if parsed.get("other"):
                            selected_codes.append("other")
                except Exception:
                    selected_codes = []
            data["_endoscopy_selected"] = selected_codes
            context.user_data["_endoscopy_procedures_edit_return"] = True
            await _show_procedures(query.message, context, edit_query=query)
            context.user_data["_conversation_state"] = ENDOSCOPY_PROCEDURES
            return ENDOSCOPY_PROCEDURES

        # ✅ التوجيه حسب flow_type - كل flow type له handler منفصل
        if flow_type == "new_consult":
            if handle_new_consult_edit_field_selection:
                return await handle_new_consult_edit_field_selection(update, context)
            else:
                logger.error("❌ [ROUTER] handle_new_consult_edit_field_selection غير متوفر")
                await query.edit_message_text("❌ **خطأ**\n\nمعالج التعديل غير متوفر.")
                return ConversationHandler.END
        elif flow_type == "periodic_followup":
            # ✅ مسار "مراجعة / عودة دورية" - handler منفصل
            logger.info("🔀 [ROUTER] التوجيه إلى periodic_followup مباشرة")
            if handle_periodic_followup_edit_field_selection:
                return await handle_periodic_followup_edit_field_selection(update, context)
            else:
                logger.error("❌ [ROUTER] handle_periodic_followup_edit_field_selection غير متوفر")
                await query.edit_message_text("❌ **خطأ**\n\nمعالج التعديل غير متوفر.")
                return ConversationHandler.END
        elif flow_type == "inpatient_followup":
            # ✅ مسار "متابعة في الرقود" - handler منفصل
            logger.info("🔀 [ROUTER] التوجيه إلى inpatient_followup مباشرة")
            if handle_inpatient_followup_edit_field_selection:
                return await handle_inpatient_followup_edit_field_selection(update, context)
            else:
                logger.error("❌ [ROUTER] handle_inpatient_followup_edit_field_selection غير متوفر")
                await query.edit_message_text("❌ **خطأ**\n\nمعالج التعديل غير متوفر.")
                return ConversationHandler.END
        elif flow_type == "followup":
            # ✅ التمييز بين "عودة دورية" و "متابعة في الرقود" بناءً على medical_action
            data = context.user_data.get("report_tmp", {})
            medical_action = data.get("medical_action", "")
            
            if medical_action == "متابعة في الرقود":
                # ✅ مسار "متابعة في الرقود" - يستخدم inpatient_followup handler
                logger.info("🔀 [ROUTER] التوجيه إلى inpatient_followup (متابعة في الرقود)")
                if handle_inpatient_followup_edit_field_selection:
                    return await handle_inpatient_followup_edit_field_selection(update, context)
                else:
                    logger.error("❌ [ROUTER] handle_inpatient_followup_edit_field_selection غير متوفر")
                    await query.edit_message_text("❌ **خطأ**\n\nمعالج التعديل غير متوفر.")
                    return ConversationHandler.END
            elif medical_action == "مراجعة / عودة دورية":
                # ✅ مسار "مراجعة / عودة دورية" - يستخدم periodic_followup handler
                logger.info("🔀 [ROUTER] التوجيه إلى periodic_followup (عودة دورية)")
                if handle_periodic_followup_edit_field_selection:
                    return await handle_periodic_followup_edit_field_selection(update, context)
                else:
                    logger.error("❌ [ROUTER] handle_periodic_followup_edit_field_selection غير متوفر")
                    await query.edit_message_text("❌ **خطأ**\n\nمعالج التعديل غير متوفر.")
                    return ConversationHandler.END
            else:
                # ✅ fallback إلى handler القديم للتوافق مع الكود القديم
                logger.warning(f"⚠️ [ROUTER] medical_action={medical_action} غير معروف - استخدام followup_edit القديم")
                if handle_followup_edit_field_selection:
                    return await handle_followup_edit_field_selection(update, context)
                else:
                    logger.error("❌ [ROUTER] handle_followup_edit_field_selection غير متوفر")
                    await query.edit_message_text("❌ **خطأ**\n\nمعالج التعديل غير متوفر.")
                    return ConversationHandler.END
        elif flow_type == "emergency":
            # ✅ Handlers منفصلة لـ emergency
            if handle_emergency_edit_field_selection:
                return await handle_emergency_edit_field_selection(update, context)
            else:
                logger.error("❌ [ROUTER] handle_emergency_edit_field_selection غير متوفر")
                await query.edit_message_text("❌ **خطأ**\n\nمعالج التعديل غير متوفر.")
                return ConversationHandler.END
        elif flow_type == "surgery_consult":
            # ✅ Handlers منفصلة لـ surgery_consult
            if handle_surgery_consult_edit_field_selection:
                return await handle_surgery_consult_edit_field_selection(update, context)
            else:
                logger.error("❌ [ROUTER] handle_surgery_consult_edit_field_selection غير متوفر")
                await query.edit_message_text("❌ **خطأ**\n\nمعالج التعديل غير متوفر.")
                return ConversationHandler.END
        elif flow_type == "operation":
            # ✅ Handlers منفصلة لـ operation
            if handle_operation_edit_field_selection:
                return await handle_operation_edit_field_selection(update, context)
            else:
                logger.error("❌ [ROUTER] handle_operation_edit_field_selection غير متوفر")
                await query.edit_message_text("❌ **خطأ**\n\nمعالج التعديل غير متوفر.")
                return ConversationHandler.END
        elif flow_type == "final_consult":
            # ✅ Handlers منفصلة لـ final_consult
            if handle_final_consult_edit_field_selection:
                return await handle_final_consult_edit_field_selection(update, context)
            else:
                logger.error("❌ [ROUTER] handle_final_consult_edit_field_selection غير متوفر")
                await query.edit_message_text("❌ **خطأ**\n\nمعالج التعديل غير متوفر.")
                return ConversationHandler.END
        elif flow_type == "admission":
            # ✅ Handlers منفصلة لـ admission
            if handle_admission_edit_field_selection:
                return await handle_admission_edit_field_selection(update, context)
            else:
                logger.error("❌ [ROUTER] handle_admission_edit_field_selection غير متوفر")
                await query.edit_message_text("❌ **خطأ**\n\nمعالج التعديل غير متوفر.")
                return ConversationHandler.END
        elif flow_type == "discharge":
            # ✅ Handlers منفصلة لـ discharge
            if handle_discharge_edit_field_selection:
                return await handle_discharge_edit_field_selection(update, context)
            else:
                logger.error("❌ [ROUTER] handle_discharge_edit_field_selection غير متوفر")
                await query.edit_message_text("❌ **خطأ**\n\nمعالج التعديل غير متوفر.")
                return ConversationHandler.END
        elif flow_type == "radiology":
            # ✅ Handlers منفصلة لـ radiology
            if handle_radiology_edit_field_selection:
                return await handle_radiology_edit_field_selection(update, context)
            else:
                logger.error("❌ [ROUTER] handle_radiology_edit_field_selection غير متوفر")
                await query.edit_message_text("❌ **خطأ**\n\nمعالج التعديل غير متوفر.")
                return ConversationHandler.END
        elif flow_type == "appointment_reschedule":
            # ✅ Handlers منفصلة لـ appointment_reschedule
            if handle_appointment_reschedule_edit_field_selection:
                return await handle_appointment_reschedule_edit_field_selection(update, context)
            else:
                logger.error("❌ [ROUTER] handle_appointment_reschedule_edit_field_selection غير متوفر")
                await query.edit_message_text("❌ **خطأ**\n\nمعالج التعديل غير متوفر.")
                return ConversationHandler.END
        elif flow_type == "rehab_physical":
            # ✅ Handlers منفصلة لـ rehab_physical
            if handle_rehab_physical_edit_field_selection:
                return await handle_rehab_physical_edit_field_selection(update, context)
            else:
                logger.error("❌ [ROUTER] handle_rehab_physical_edit_field_selection غير متوفر")
                await query.edit_message_text("❌ **خطأ**\n\nمعالج التعديل غير متوفر.")
                return ConversationHandler.END
        elif flow_type in ["rehab_device", "device"]:
            # ✅ Handlers منفصلة لـ rehab_device/device
            if handle_rehab_device_edit_field_selection:
                return await handle_rehab_device_edit_field_selection(update, context)
            else:
                logger.error("❌ [ROUTER] handle_rehab_device_edit_field_selection غير متوفر")
                await query.edit_message_text("❌ **خطأ**\n\nمعالج التعديل غير متوفر.")
                return ConversationHandler.END
        elif flow_type == "radiation_therapy":
            # ✅ Handlers منفصلة لـ radiation_therapy (جلسة إشعاعي)
            if handle_radiation_therapy_edit_field_selection:
                return await handle_radiation_therapy_edit_field_selection(update, context)
            else:
                logger.error("❌ [ROUTER] handle_radiation_therapy_edit_field_selection غير متوفر")
                await query.edit_message_text("❌ **خطأ**\n\nمعالج التعديل غير متوفر.")
                return ConversationHandler.END
        elif flow_type in TREATMENT_AND_ENDOSCOPY_FLOWS:
            # ✅ جلسات العلاج/الأورام (كيماوي/موجّه/مناعي/غسيل الكلى/المدمج) والمناظير
            if handle_treatment_endoscopy_edit_field_selection:
                return await handle_treatment_endoscopy_edit_field_selection(update, context)
            else:
                logger.error("❌ [ROUTER] handle_treatment_endoscopy_edit_field_selection غير متوفر")
                await query.edit_message_text("❌ **خطأ**\n\nمعالج التعديل غير متوفر.")
                return ConversationHandler.END
        else:
            logger.warning(f"⚠️ [ROUTER] flow_type={flow_type} - handlers غير متوفرة بعد")
            await query.edit_message_text("⚠️ **قيد التطوير**\n\nمعالجة التعديل لهذا المسار قيد التطوير.")
            return ConversationHandler.END
            
    except Exception as e:
        logger.error(f"❌ [ROUTER] خطأ في route_edit_field_selection: {e}", exc_info=True)
        try:
            query = update.callback_query
            await query.edit_message_text(
                "❌ **حدث خطأ أثناء التوجيه**\n\n"
                "يرجى المحاولة مرة أخرى.",
                parse_mode="Markdown"
            )
        except Exception:
            logger.debug("تم تجاهل استثناء في route_edit_field_selection", exc_info=True)
        return ConversationHandler.END


# =============================
# Field Input Router
# =============================

async def route_edit_field_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    ✅ Router لتوجيه إدخال القيمة الجديدة إلى handler المناسب
    كل flow type له handler منفصل تماماً
    """
    try:
        # محاولة الحصول على flow_type من عدة مصادر
        flow_type = (
            context.user_data.get("edit_flow_type") or 
            context.user_data.get("report_tmp", {}).get("current_flow") or
            context.user_data.get("report_tmp", {}).get("flow_type")
        )
        
        if not flow_type:
            logger.warning("⚠️ [ROUTER] route_edit_field_input: لا يوجد flow_type - محاولة استعادة من السياق")
            
            # محاولة استعادة flow_type من medical_action
            data = context.user_data.get("report_tmp", {})
            medical_action = data.get("medical_action", "")
            
            # محاولة تحديد flow_type من medical_action
            if medical_action:
                action_to_flow = {
                    "استشارة جديدة": "new_consult",
                    "متابعة في الرقود": "inpatient_followup",
                    "مراجعة / عودة دورية": "periodic_followup",
                    "طوارئ": "emergency",
                    "عملية": "operation",
                    "ترقيد": "admission",
                    "خروج من المستشفى": "discharge",
                    "استشارة أخيرة": "final_consult",
                    "أشعة وفحوصات": "radiology",
                    "تأجيل موعد": "appointment_reschedule",
                    "حجز موعد": "appointment_reschedule",
                    "علاج طبيعي وإعادة تأهيل": "rehab_physical",
                    "جلسة إشعاعي": "radiation_therapy",
                    "استشارة التخدير": "anesthesia_consult"
                }
                flow_type = action_to_flow.get(medical_action)
                if flow_type:
                    logger.info(f"✅ [ROUTER] تم استعادة flow_type={flow_type} من medical_action={medical_action}")
                    context.user_data["edit_flow_type"] = flow_type
                    data["current_flow"] = flow_type
        
        if not flow_type:
            logger.error("❌ [ROUTER] route_edit_field_input: لا يمكن تحديد flow_type - إنهاء المحادثة")
            if update.message:
                await update.message.reply_text(
                    "⚠️ **حدث خطأ**\n\n"
                    "لم يتم العثور على نوع التقرير.\n\n"
                    "يرجى البدء من جديد باستخدام زر '➕ إضافة تقرير جديد'.",
                    parse_mode="Markdown"
                )
            return ConversationHandler.END

        logger.info(f"🔀 [ROUTER] route_edit_field_input: flow_type={flow_type}")
        
        # ✅ التوجيه حسب flow_type - كل flow type له handler منفصل
        if flow_type == "new_consult":
            if handle_new_consult_edit_field_input:
                return await handle_new_consult_edit_field_input(update, context)
            else:
                logger.error("❌ [ROUTER] handle_new_consult_edit_field_input غير متوفر")
                return ConversationHandler.END
        elif flow_type in ["followup", "periodic_followup", "inpatient_followup"]:
            # ✅ التمييز بين "عودة دورية" و "متابعة في الرقود" بناءً على edit_flow_type أولاً، ثم medical_action
            edit_flow_type = context.user_data.get("edit_flow_type")
            data = context.user_data.get("report_tmp", {})
            medical_action = data.get("medical_action", "")
            
            logger.info(f"🔀 [ROUTER] route_edit_field_input: flow_type={flow_type}, edit_flow_type={edit_flow_type}, medical_action={medical_action}")
            
            # ✅ التحقق من edit_flow_type إذا كان محدداً (من handle_field_selection)
            if edit_flow_type == "periodic_followup" or flow_type == "periodic_followup":
                logger.info("🔀 [ROUTER] التوجيه إلى periodic_followup")
                # ✅ تعيين edit_flow_type بشكل صريح للتأكد
                context.user_data["edit_flow_type"] = "periodic_followup"
                if handle_periodic_followup_edit_field_input:
                    return await handle_periodic_followup_edit_field_input(update, context)
                else:
                    logger.error("❌ [ROUTER] handle_periodic_followup_edit_field_input غير متوفر")
                    return ConversationHandler.END
            elif edit_flow_type == "inpatient_followup" or flow_type == "inpatient_followup":
                logger.info("🔀 [ROUTER] التوجيه إلى inpatient_followup")
                # ✅ تعيين edit_flow_type بشكل صريح للتأكد
                context.user_data["edit_flow_type"] = "inpatient_followup"
                if handle_inpatient_followup_edit_field_input:
                    return await handle_inpatient_followup_edit_field_input(update, context)
                else:
                    logger.error("❌ [ROUTER] handle_inpatient_followup_edit_field_input غير متوفر")
                    return ConversationHandler.END
            elif medical_action == "متابعة في الرقود":
                # ✅ مسار "متابعة في الرقود" - يستخدم inpatient_followup handler
                logger.info("🔀 [ROUTER] التوجيه إلى inpatient_followup (متابعة في الرقود)")
                # ✅ تعيين edit_flow_type بشكل صريح
                context.user_data["edit_flow_type"] = "inpatient_followup"
                if handle_inpatient_followup_edit_field_input:
                    return await handle_inpatient_followup_edit_field_input(update, context)
                else:
                    logger.error("❌ [ROUTER] handle_inpatient_followup_edit_field_input غير متوفر")
                    return ConversationHandler.END
            elif medical_action == "مراجعة / عودة دورية":
                # ✅ مسار "مراجعة / عودة دورية" - يستخدم periodic_followup handler
                logger.info("🔀 [ROUTER] التوجيه إلى periodic_followup (عودة دورية)")
                # ✅ تعيين edit_flow_type بشكل صريح
                context.user_data["edit_flow_type"] = "periodic_followup"
                if handle_periodic_followup_edit_field_input:
                    return await handle_periodic_followup_edit_field_input(update, context)
                else:
                    logger.error("❌ [ROUTER] handle_periodic_followup_edit_field_input غير متوفر")
                    return ConversationHandler.END
            else:
                # ✅ fallback إلى handler القديم للتوافق مع الكود القديم
                logger.warning(f"⚠️ [ROUTER] medical_action={medical_action} غير معروف - استخدام followup_edit القديم")
                if handle_followup_edit_field_input:
                    return await handle_followup_edit_field_input(update, context)
                else:
                    logger.error("❌ [ROUTER] handle_followup_edit_field_input غير متوفر")
                    return ConversationHandler.END
        elif flow_type == "emergency":
            # ✅ Handlers منفصلة لـ emergency
            if handle_emergency_edit_field_input:
                return await handle_emergency_edit_field_input(update, context)
            else:
                logger.error("❌ [ROUTER] handle_emergency_edit_field_input غير متوفر")
                return ConversationHandler.END
        elif flow_type == "surgery_consult":
            # ✅ Handlers منفصلة لـ surgery_consult
            if handle_surgery_consult_edit_field_input:
                return await handle_surgery_consult_edit_field_input(update, context)
            else:
                logger.error("❌ [ROUTER] handle_surgery_consult_edit_field_input غير متوفر")
                return ConversationHandler.END
        elif flow_type == "operation":
            # ✅ Handlers منفصلة لـ operation
            if handle_operation_edit_field_input:
                return await handle_operation_edit_field_input(update, context)
            else:
                logger.error("❌ [ROUTER] handle_operation_edit_field_input غير متوفر")
                return ConversationHandler.END
        elif flow_type == "final_consult":
            # ✅ Handlers منفصلة لـ final_consult
            if handle_final_consult_edit_field_input:
                return await handle_final_consult_edit_field_input(update, context)
            else:
                logger.error("❌ [ROUTER] handle_final_consult_edit_field_input غير متوفر")
                return ConversationHandler.END
        elif flow_type == "admission":
            # ✅ Handlers منفصلة لـ admission
            if handle_admission_edit_field_input:
                return await handle_admission_edit_field_input(update, context)
            else:
                logger.error("❌ [ROUTER] handle_admission_edit_field_input غير متوفر")
                return ConversationHandler.END
        elif flow_type == "discharge":
            # ✅ Handlers منفصلة لـ discharge
            if handle_discharge_edit_field_input:
                return await handle_discharge_edit_field_input(update, context)
            else:
                logger.error("❌ [ROUTER] handle_discharge_edit_field_input غير متوفر")
                return ConversationHandler.END
        elif flow_type == "radiology":
            # ✅ Handlers منفصلة لـ radiology
            if handle_radiology_edit_field_input:
                return await handle_radiology_edit_field_input(update, context)
            else:
                logger.error("❌ [ROUTER] handle_radiology_edit_field_input غير متوفر")
                return ConversationHandler.END
        elif flow_type == "appointment_reschedule":
            # ✅ Handlers منفصلة لـ appointment_reschedule
            if handle_appointment_reschedule_edit_field_input:
                return await handle_appointment_reschedule_edit_field_input(update, context)
            else:
                logger.error("❌ [ROUTER] handle_appointment_reschedule_edit_field_input غير متوفر")
                return ConversationHandler.END
        elif flow_type == "rehab_physical":
            # ✅ Handlers منفصلة لـ rehab_physical
            if handle_rehab_physical_edit_field_input:
                return await handle_rehab_physical_edit_field_input(update, context)
            else:
                logger.error("❌ [ROUTER] handle_rehab_physical_edit_field_input غير متوفر")
                return ConversationHandler.END
        elif flow_type in ["rehab_device", "device"]:
            # ✅ Handlers منفصلة لـ rehab_device/device
            if handle_rehab_device_edit_field_input:
                return await handle_rehab_device_edit_field_input(update, context)
            else:
                logger.error("❌ [ROUTER] handle_rehab_device_edit_field_input غير متوفر")
                return ConversationHandler.END
        elif flow_type == "radiation_therapy":
            # ✅ Handlers منفصلة لـ radiation_therapy (جلسة إشعاعي)
            if handle_radiation_therapy_edit_field_input:
                return await handle_radiation_therapy_edit_field_input(update, context)
            else:
                logger.error("❌ [ROUTER] handle_radiation_therapy_edit_field_input غير متوفر")
                return ConversationHandler.END
        elif flow_type in TREATMENT_AND_ENDOSCOPY_FLOWS:
            # ✅ جلسات العلاج/الأورام (كيماوي/موجّه/مناعي/غسيل الكلى/المدمج) والمناظير
            if handle_treatment_endoscopy_edit_field_input:
                return await handle_treatment_endoscopy_edit_field_input(update, context)
            else:
                logger.error("❌ [ROUTER] handle_treatment_endoscopy_edit_field_input غير متوفر")
                return ConversationHandler.END
        else:
            logger.warning(f"⚠️ [ROUTER] flow_type={flow_type} غير معروف - تجاهل")
            return ConversationHandler.END
            
    except Exception as e:
        logger.error(f"❌ [ROUTER] خطأ في route_edit_field_input: {e}", exc_info=True)
        return ConversationHandler.END

