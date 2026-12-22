# =============================
# execute_smart_state_action.py
# تنفيذ الإجراء الذكي للخطوة المستهدفة - مستخرج من الـ monolith
# =============================

import logging
from telegram import InlineKeyboardMarkup, InlineKeyboardButton

from .states import (
    STATE_SELECT_DATE, STATE_SELECT_PATIENT, STATE_SELECT_HOSPITAL,
    STATE_SELECT_DEPARTMENT, STATE_SELECT_SUBDEPARTMENT, STATE_SELECT_DOCTOR,
    STATE_SELECT_ACTION_TYPE,
    NEW_CONSULT_COMPLAINT, NEW_CONSULT_DIAGNOSIS, NEW_CONSULT_DECISION,
    NEW_CONSULT_TESTS, NEW_CONSULT_FOLLOWUP_DATE, NEW_CONSULT_FOLLOWUP_REASON,
    NEW_CONSULT_TRANSLATOR, NEW_CONSULT_CONFIRM,
    FOLLOWUP_COMPLAINT, FOLLOWUP_DIAGNOSIS, FOLLOWUP_DECISION, FOLLOWUP_ROOM_FLOOR,
    FOLLOWUP_DATE_TIME, FOLLOWUP_REASON, FOLLOWUP_TRANSLATOR, FOLLOWUP_CONFIRM,
    EMERGENCY_COMPLAINT, EMERGENCY_DIAGNOSIS, EMERGENCY_DECISION,
    EMERGENCY_STATUS, EMERGENCY_ADMISSION_NOTES, EMERGENCY_OPERATION_DETAILS,
    EMERGENCY_ADMISSION_TYPE, EMERGENCY_ROOM_NUMBER,
    EMERGENCY_DATE_TIME, EMERGENCY_REASON, EMERGENCY_TRANSLATOR, EMERGENCY_CONFIRM,
    ADMISSION_REASON, ADMISSION_ROOM, ADMISSION_NOTES,
    ADMISSION_FOLLOWUP_DATE, ADMISSION_FOLLOWUP_REASON,
    ADMISSION_TRANSLATOR, ADMISSION_CONFIRM,
    SURGERY_CONSULT_DIAGNOSIS, SURGERY_CONSULT_DECISION, SURGERY_CONSULT_NAME_EN,
    SURGERY_CONSULT_SUCCESS_RATE, SURGERY_CONSULT_BENEFIT_RATE, SURGERY_CONSULT_TESTS,
    SURGERY_CONSULT_FOLLOWUP_DATE, SURGERY_CONSULT_FOLLOWUP_REASON,
    SURGERY_CONSULT_TRANSLATOR, SURGERY_CONSULT_CONFIRM,
    OPERATION_DETAILS_AR, OPERATION_NAME_EN, OPERATION_NOTES,
    OPERATION_FOLLOWUP_DATE, OPERATION_FOLLOWUP_REASON,
    OPERATION_TRANSLATOR, OPERATION_CONFIRM,
    FINAL_CONSULT_DIAGNOSIS, FINAL_CONSULT_DECISION, FINAL_CONSULT_RECOMMENDATIONS,
    FINAL_CONSULT_TRANSLATOR, FINAL_CONSULT_CONFIRM,
    DISCHARGE_TYPE, DISCHARGE_ADMISSION_SUMMARY, DISCHARGE_OPERATION_DETAILS,
    DISCHARGE_OPERATION_NAME_EN, DISCHARGE_FOLLOWUP_DATE, DISCHARGE_FOLLOWUP_REASON,
    DISCHARGE_TRANSLATOR, DISCHARGE_CONFIRM,
    REHAB_TYPE, PHYSICAL_THERAPY_DETAILS, PHYSICAL_THERAPY_FOLLOWUP_DATE,
    PHYSICAL_THERAPY_FOLLOWUP_REASON, PHYSICAL_THERAPY_TRANSLATOR, PHYSICAL_THERAPY_CONFIRM,
    DEVICE_NAME_DETAILS, DEVICE_FOLLOWUP_DATE, DEVICE_FOLLOWUP_REASON,
    DEVICE_TRANSLATOR, DEVICE_CONFIRM,
    RADIOLOGY_TYPE, RADIOLOGY_DELIVERY_DATE, RADIOLOGY_TRANSLATOR, RADIOLOGY_CONFIRM,
    APP_RESCHEDULE_REASON, APP_RESCHEDULE_RETURN_DATE, APP_RESCHEDULE_RETURN_REASON,
    APP_RESCHEDULE_TRANSLATOR, APP_RESCHEDULE_CONFIRM,
    CHEMO_CYCLES_TOTAL, CHEMO_CYCLES_UNIFORM_CHOICE, CHEMO_CYCLES_UNIFORM_COUNT,
    CHEMO_CYCLES_CUSTOM_ENTRY, TREATMENT_PLAN_SETUP, TREATMENT_PLAN_DISPLAY,
    TREATMENT_PLAN_EDIT_VALUE, TREATMENT_PLAN_EDIT_REASON, TREATMENT_PLAN_MANUAL_SESSION,
    TREATMENT_COMPLAINT, TREATMENT_NOTES, TREATMENT_FOLLOWUP_DATE,
    TREATMENT_FOLLOWUP_REASON, TREATMENT_TRANSLATOR, TREATMENT_CONFIRM,
    ONCOLOGY_QUEUE_TOTAL, ONCOLOGY_QUEUE_CURRENT, ONCOLOGY_QUEUE_CHEMO_SESSION,
    ONCOLOGY_DELIVERY_DAYS, ONCOLOGY_DELIVERY_MODE,
    TREATMENT_DIALYSIS_SESSION, TREATMENT_DIALYSIS_NEXT_DATE,
    TREATMENT_CHEMO_SESSION_NUMBER,
    TRANSPLANT_TYPE, TRANSPLANT_PARTY, TRANSPLANT_DETAILS,
    TRANSPLANT_FOLLOWUP_DATE, TRANSPLANT_FOLLOWUP_REASON,
    TRANSPLANT_TRANSLATOR, TRANSPLANT_CONFIRM,
    RADIATION_THERAPY_TYPE, RADIATION_THERAPY_SESSION_NUMBER,
    RADIATION_THERAPY_REMAINING, RADIATION_THERAPY_EDIT_REASON,
    RADIATION_THERAPY_NOTES, RADIATION_THERAPY_RETURN_DATE,
    RADIATION_THERAPY_RETURN_REASON, RADIATION_THERAPY_TRANSLATOR,
    RADIATION_THERAPY_CONFIRM,
    ENDOSCOPY_COMPLAINT, ENDOSCOPY_TYPE, ENDOSCOPY_RESULT,
    ENDOSCOPY_PROCEDURES, ENDOSCOPY_PROCEDURES_OTHER, ENDOSCOPY_NOTES,
    ENDOSCOPY_FOLLOWUP_DATE, ENDOSCOPY_FOLLOWUP_REASON,
    ENDOSCOPY_TRANSLATOR, ENDOSCOPY_CONFIRM,
    ANESTHESIA_DECISION, ANESTHESIA_NOTES, ANESTHESIA_TESTS, ANESTHESIA_FOLLOWUP_ASK,
    ANESTHESIA_FOLLOWUP_DATE, ANESTHESIA_FOLLOWUP_REASON, ANESTHESIA_TRANSLATOR, ANESTHESIA_CONFIRM,
)
from .utils import _nav_buttons
from .flows.oncology_plan import PLAN_STATES as _PLAN_STATES
from .smart_state_renderer import SmartStateRenderer

logger = logging.getLogger(__name__)


def _get_smart_nav_manager():
    from services.smart_navigation_manager import smart_nav_manager
    return smart_nav_manager


async def execute_smart_state_action(target_step, flow_type, update, context):
    """
    تنفيذ الإجراء المناسب للخطوة المستهدفة مع ضمان إعادة العرض الصحيح
    يتعامل مع جميع الخطوات في جميع التدفقات
    """
    logger.debug(f"🎯 Executing SMART action for step: {target_step}, flow: {flow_type}")

    # حماية تلقائية لمسار متابعة في الرقود
    FOLLOWUP_ROOM_FLOOR_VAL = 19
    if target_step == FOLLOWUP_ROOM_FLOOR_VAL and flow_type != 'followup':
        logger.warning(f"⚠️ Auto-fixing flow_type to 'followup' for FOLLOWUP_ROOM_FLOOR step (was: {flow_type})")
        flow_type = 'followup'

    report_tmp = context.user_data.get("report_tmp", {})
    medical_action = report_tmp.get("medical_action", "")
    if medical_action == "مراجعة / عودة دورية" and flow_type != 'periodic_followup':
        logger.info(f"✅ Auto-setting flow_type to 'periodic_followup' based on medical_action (was: {flow_type})")
        flow_type = 'periodic_followup'

    context.user_data['_conversation_state'] = target_step

    state_value_to_name = {
        NEW_CONSULT_COMPLAINT: 'COMPLAINT',
        NEW_CONSULT_DIAGNOSIS: 'DIAGNOSIS',
        NEW_CONSULT_DECISION: 'DECISION',
        NEW_CONSULT_TESTS: 'TESTS',
        NEW_CONSULT_FOLLOWUP_DATE: 'FOLLOWUP_DATE',
        NEW_CONSULT_FOLLOWUP_REASON: 'FOLLOWUP_REASON',
        NEW_CONSULT_TRANSLATOR: 'TRANSLATOR',
        FOLLOWUP_COMPLAINT: 'FOLLOWUP_COMPLAINT',
        FOLLOWUP_DIAGNOSIS: 'FOLLOWUP_DIAGNOSIS',
        FOLLOWUP_DECISION: 'FOLLOWUP_DECISION',
        FOLLOWUP_ROOM_FLOOR: 'FOLLOWUP_ROOM_FLOOR',
        FOLLOWUP_DATE_TIME: 'FOLLOWUP_DATE_TIME',
        FOLLOWUP_REASON: 'FOLLOWUP_REASON',
        FOLLOWUP_TRANSLATOR: 'TRANSLATOR',
        EMERGENCY_COMPLAINT: 'COMPLAINT',
        EMERGENCY_DIAGNOSIS: 'DIAGNOSIS',
        EMERGENCY_DECISION: 'DECISION',
        EMERGENCY_STATUS: 'STATUS',
        EMERGENCY_ADMISSION_NOTES: 'EMERGENCY_ADMISSION_NOTES',
        EMERGENCY_OPERATION_DETAILS: 'EMERGENCY_OPERATION_DETAILS',
        EMERGENCY_ADMISSION_TYPE: 'ADMISSION_TYPE',
        EMERGENCY_ROOM_NUMBER: 'ROOM',
        EMERGENCY_DATE_TIME: 'FOLLOWUP_DATE',
        EMERGENCY_REASON: 'FOLLOWUP_REASON',
        EMERGENCY_TRANSLATOR: 'TRANSLATOR',
        ADMISSION_REASON: 'REASON',
        ADMISSION_ROOM: 'ROOM',
        ADMISSION_NOTES: 'NOTES',
        ADMISSION_FOLLOWUP_DATE: 'FOLLOWUP_DATE',
        ADMISSION_FOLLOWUP_REASON: 'FOLLOWUP_REASON',
        ADMISSION_TRANSLATOR: 'TRANSLATOR',
        SURGERY_CONSULT_DIAGNOSIS: 'DIAGNOSIS',
        SURGERY_CONSULT_DECISION: 'DECISION',
        SURGERY_CONSULT_NAME_EN: 'NAME_EN',
        SURGERY_CONSULT_SUCCESS_RATE: 'SUCCESS_RATE',
        SURGERY_CONSULT_BENEFIT_RATE: 'BENEFIT_RATE',
        SURGERY_CONSULT_TESTS: 'TESTS',
        SURGERY_CONSULT_FOLLOWUP_DATE: 'FOLLOWUP_DATE',
        SURGERY_CONSULT_FOLLOWUP_REASON: 'FOLLOWUP_REASON',
        SURGERY_CONSULT_TRANSLATOR: 'TRANSLATOR',
        OPERATION_DETAILS_AR: 'DETAILS_AR',
        OPERATION_NAME_EN: 'NAME_EN',
        OPERATION_NOTES: 'NOTES',
        OPERATION_FOLLOWUP_DATE: 'FOLLOWUP_DATE',
        OPERATION_FOLLOWUP_REASON: 'FOLLOWUP_REASON',
        OPERATION_TRANSLATOR: 'TRANSLATOR',
        FINAL_CONSULT_DIAGNOSIS: 'DIAGNOSIS',
        FINAL_CONSULT_DECISION: 'DECISION',
        FINAL_CONSULT_RECOMMENDATIONS: 'RECOMMENDATIONS',
        FINAL_CONSULT_TRANSLATOR: 'TRANSLATOR',
        DISCHARGE_TYPE: 'DISCHARGE_TYPE',
        DISCHARGE_ADMISSION_SUMMARY: 'ADMISSION_SUMMARY',
        DISCHARGE_OPERATION_DETAILS: 'OPERATION_DETAILS',
        DISCHARGE_OPERATION_NAME_EN: 'NAME_EN',
        DISCHARGE_FOLLOWUP_DATE: 'FOLLOWUP_DATE',
        DISCHARGE_FOLLOWUP_REASON: 'FOLLOWUP_REASON',
        DISCHARGE_TRANSLATOR: 'TRANSLATOR',
        REHAB_TYPE: 'REHAB_TYPE',
        PHYSICAL_THERAPY_DETAILS: 'THERAPY_DETAILS',
        PHYSICAL_THERAPY_FOLLOWUP_DATE: 'FOLLOWUP_DATE',
        PHYSICAL_THERAPY_FOLLOWUP_REASON: 'FOLLOWUP_REASON',
        PHYSICAL_THERAPY_TRANSLATOR: 'TRANSLATOR',
        DEVICE_NAME_DETAILS: 'DEVICE_DETAILS',
        DEVICE_FOLLOWUP_DATE: 'FOLLOWUP_DATE',
        DEVICE_FOLLOWUP_REASON: 'FOLLOWUP_REASON',
        DEVICE_TRANSLATOR: 'TRANSLATOR',
        RADIOLOGY_TYPE: 'RADIOLOGY_TYPE',
        RADIOLOGY_DELIVERY_DATE: 'DELIVERY_DATE',
        RADIOLOGY_TRANSLATOR: 'TRANSLATOR',
        RADIOLOGY_CONFIRM: 'CONFIRM',
        APP_RESCHEDULE_REASON: 'RESCHEDULE_REASON',
        APP_RESCHEDULE_RETURN_DATE: 'RETURN_DATE',
        APP_RESCHEDULE_RETURN_REASON: 'RETURN_REASON',
        APP_RESCHEDULE_TRANSLATOR: 'TRANSLATOR',
        APP_RESCHEDULE_CONFIRM: 'CONFIRM',
        NEW_CONSULT_CONFIRM: 'CONFIRM',
        FOLLOWUP_CONFIRM: 'CONFIRM',
        SURGERY_CONSULT_CONFIRM: 'CONFIRM',
        EMERGENCY_CONFIRM: 'CONFIRM',
        ADMISSION_CONFIRM: 'CONFIRM',
        OPERATION_CONFIRM: 'CONFIRM',
        FINAL_CONSULT_CONFIRM: 'CONFIRM',
        DISCHARGE_CONFIRM: 'CONFIRM',
        PHYSICAL_THERAPY_CONFIRM: 'CONFIRM',
        DEVICE_CONFIRM: 'CONFIRM',
        TREATMENT_COMPLAINT: 'COMPLAINT',
        TREATMENT_NOTES: 'NOTES',
        TREATMENT_FOLLOWUP_DATE: 'FOLLOWUP_DATE_TIME',
        TREATMENT_FOLLOWUP_REASON: 'FOLLOWUP_REASON',
        TREATMENT_TRANSLATOR: 'TRANSLATOR',
        TREATMENT_CONFIRM: 'CONFIRM',
        TRANSPLANT_FOLLOWUP_DATE: 'FOLLOWUP_DATE_TIME',
        TRANSPLANT_FOLLOWUP_REASON: 'FOLLOWUP_REASON',
        TRANSPLANT_TRANSLATOR: 'TRANSLATOR',
        TRANSPLANT_CONFIRM: 'CONFIRM',
        # ✅ جلسة إشعاعي + المناظير — الحقول التي تغطّيها الفروع العامة أدناه
        # بالاسم (TRANSLATOR/CONFIRM/التواريخ/الأسباب/الملاحظات/الشكوى).
        # ⚠️ الحقول ذات الشاشات الخاصة (نوع الإشعاعي، عدد الجلسات، نوع
        # المنظار، الإجراءات...) عمداً **ليست هنا**: تركها بلا اسم يُبقي
        # step_name رقماً فلا يلتقطها أي فرع عام بالخطأ، ويصل التنفيذ
        # لفرعها المخصَّص في نهاية السلسلة — نفس نمط TRANSPLANT/ONCOLOGY.
        RADIATION_THERAPY_NOTES:         'NOTES',
        RADIATION_THERAPY_RETURN_DATE:   'RETURN_DATE',
        RADIATION_THERAPY_RETURN_REASON: 'RETURN_REASON',
        RADIATION_THERAPY_TRANSLATOR:    'TRANSLATOR',
        RADIATION_THERAPY_CONFIRM:       'CONFIRM',
        ENDOSCOPY_COMPLAINT:             'COMPLAINT',
        ENDOSCOPY_NOTES:                 'NOTES',
        ENDOSCOPY_FOLLOWUP_DATE:         'FOLLOWUP_DATE',
        ENDOSCOPY_FOLLOWUP_REASON:       'FOLLOWUP_REASON',
        ENDOSCOPY_TRANSLATOR:            'TRANSLATOR',
        ENDOSCOPY_CONFIRM:               'CONFIRM',
        # شاشتا الفحوصات و«هل يوجد تاريخ عودة؟» لهما أزرار خاصة ⇒ فرع مخصَّص أدناه
        ANESTHESIA_DECISION:             'DECISION',
        ANESTHESIA_NOTES:                'NOTES',
        ANESTHESIA_FOLLOWUP_DATE:        'FOLLOWUP_DATE',
        ANESTHESIA_FOLLOWUP_REASON:      'FOLLOWUP_REASON',
        ANESTHESIA_TRANSLATOR:           'TRANSLATOR',
        ANESTHESIA_CONFIRM:              'CONFIRM',
    }

    if isinstance(target_step, int):
        step_name = state_value_to_name.get(target_step, str(target_step))
    else:
        step_name = str(target_step)

    logger.info(f"🎯 Step name for comparison: {step_name}")

    try:
        if target_step == STATE_SELECT_DATE:
            _q = update.callback_query if update.callback_query else None
            _msg = _q.message if _q else update.message
            from .date_time_handlers import render_date_selection as _render_date
            await _render_date(_msg, context, query=_q)
            return target_step

        elif target_step == STATE_SELECT_PATIENT:
            await SmartStateRenderer.ensure_search_context(context, 'patient')
            _q = update.callback_query if update.callback_query else None
            _msg = _q.message if _q else update.message
            await SmartStateRenderer.render_patient_selection(_msg, context, query=_q,
                                                               restore=True, update=update)
            return target_step

        elif target_step == STATE_SELECT_HOSPITAL:
            await SmartStateRenderer.ensure_search_context(context, 'hospital')
            _q = update.callback_query if update.callback_query else None
            _msg = _q.message if _q else update.message
            from .hospital_handlers import show_hospitals_menu
            await show_hospitals_menu(_msg, context, query=_q, restore=True)
            return target_step

        elif target_step == STATE_SELECT_DEPARTMENT:
            await SmartStateRenderer.ensure_search_context(context, 'department')
            _q = update.callback_query if update.callback_query else None
            _msg = _q.message if _q else update.message
            from .department_handlers import show_departments_menu
            await show_departments_menu(_msg, context, query=_q, restore=True)
            return target_step

        elif target_step == STATE_SELECT_SUBDEPARTMENT:
            await SmartStateRenderer.ensure_search_context(context, 'subdepartment')
            main_dept = context.user_data.get('report_tmp', {}).get('main_department', 'الجراحة')
            from .department_handlers import show_subdepartment_options
            await show_subdepartment_options(update.callback_query.message, context, main_dept)
            return target_step

        elif target_step == STATE_SELECT_DOCTOR:
            await SmartStateRenderer.ensure_search_context(context, 'doctor')
            _q = update.callback_query if update.callback_query else None
            _msg = _q.message if _q else update.message
            await SmartStateRenderer.render_doctor_selection(_msg, context, query=_q)
            return target_step

        elif target_step == STATE_SELECT_ACTION_TYPE:
            _q = update.callback_query if update.callback_query else None
            _msg = _q.message if _q else update.message
            report_tmp = context.user_data.get("report_tmp", {})
            # 🔙 العودة للقائمة الفرعية التي جاء منها المستخدم لا للرئيسية
            # (بلاغ 2026-12-12: رجوع من أول شاشة جلسات ⇐ أزرار الاستشارات/الجلسات).
            _back_menu = report_tmp.pop("_action_back_menu", None)
            report_tmp.pop("_plan_pending", None)
            _prev_flow = report_tmp.get("current_flow")
            if _q and (_back_menu or _prev_flow == "treatment_dialysis"):
                for _k in ("medical_action", "action_type", "current_flow", "_onc_queue",
                           "_onc_summaries", "_onc_selected_snapshot", "_onc_current_type"):
                    report_tmp.pop(_k, None)
                context.user_data['_conversation_state'] = target_step
                if _back_menu and _back_menu.get("menu") == "onc":
                    from .flows.oncology_multiselect import _SCREEN_TEXT, _build_multiselect_keyboard
                    sel = list(_back_menu.get("selected") or [])
                    report_tmp["_onc_selected"] = sel
                    await _q.edit_message_text(_SCREEN_TEXT, reply_markup=_build_multiselect_keyboard(set(sel)),
                                               parse_mode="Markdown")
                else:
                    from .action_type_handlers import _build_treatment_sessions_menu
                    _t, _kb, _ = _build_treatment_sessions_menu()
                    await _q.edit_message_text(_t, reply_markup=_kb, parse_mode="Markdown")
                return target_step
            report_tmp.pop("medical_action", None)
            report_tmp.pop("action_type", None)
            report_tmp.pop("current_flow", None)
            from .action_type_handlers import show_action_type_menu
            await show_action_type_menu(_msg, context, query=_q)
            return target_step

        elif 'TRANSLATOR' in step_name:
            # عند الرجوع من المترجم — أعد عرض بوابة "هل يوجد تقرير طبي؟"
            _rt = context.user_data.get("report_tmp", {})
            _rt.pop("_medical_report_step_done", None)
            _rt.pop("_medical_attachments", None)
            _rt.pop("no_paper_report_reason", None)

            _pending_flow = _rt.get("_pending_translator_flow", flow_type)
            if flow_type == "operation":
                gate_text = "📎 **هل يوجد تقرير طبي او صور للعملية؟**\n\n• ✅ يوجد تقرير طبي\n• 🟡 لم يجهز بعد\n• ❌ لا يوجد تقرير"
            elif flow_type in ("rehab_physical", "rehab_device", "device"):
                gate_text = "📎 **هل يوجد صور او فيدوهات للتمارين؟**\n\n• ✅ يوجد تقرير طبي\n• 🟡 لم يجهز بعد\n• ❌ لا يوجد تقرير"
            else:
                gate_text = "📎 **هل يوجد تقرير طبي؟**\n\n• ✅ يوجد تقرير طبي\n• 🟡 لم يجهز بعد\n• ❌ لا يوجد تقرير"

            # ✅ بوابة موحّدة بثلاث حالات (مصدر واحد مشترَك، بلا زر "تخطي")
            from .flows.shared import build_medical_report_gate_keyboard
            await update.callback_query.edit_message_text(
                gate_text,
                reply_markup=build_medical_report_gate_keyboard(),
                parse_mode="Markdown",
            )
            context.user_data["_conversation_state"] = "MEDICAL_REPORT_ASK"
            return "MEDICAL_REPORT_ASK"

        elif step_name == 'FOLLOWUP_DATE_TIME' or 'FOLLOWUP_DATE' in step_name or 'DELIVERY_DATE' in step_name or 'RETURN_DATE' in step_name:
            if 'DELIVERY_DATE' in step_name and flow_type == 'radiology':
                from .flows.radiology import _render_radiology_calendar
                await _render_radiology_calendar(update.callback_query.message, context)
            elif 'RETURN_DATE' in step_name and flow_type == 'app_reschedule':
                from .flows.app_reschedule import _show_reschedule_calendar
                await _show_reschedule_calendar(update.callback_query.message, context)
            else:
                from .flows.new_consult import _render_followup_calendar
                await _render_followup_calendar(update.callback_query.message, context)
            return target_step

        elif 'FOLLOWUP_REASON' in step_name or 'RETURN_REASON' in step_name:
            current_value = context.user_data.get("report_tmp", {}).get("followup_reason", "")
            message_text = "✍️ **سبب العودة**\n\nيرجى إدخال سبب العودة:"
            if current_value:
                message_text += f"\n\n📋 **القيمة الحالية:**\n```\n{current_value}\n```"
            await update.callback_query.edit_message_text(
                message_text,
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif 'COMPLAINT' in step_name:
            current_value = context.user_data.get("report_tmp", {}).get("complaint", "")
            if flow_type == 'followup':
                complaint_label = "💬 **شكوى المريض**\n\nأدخل حالة المريض اليومية:"
            elif flow_type == 'periodic_followup':
                complaint_label = "💬 **مراجعة / عودة دورية**\n\nأدخل شكوى المريض:"
            else:
                complaint_label = "💬 **شكوى المريض**\n\nيرجى إدخال شكوى المريض:"
            if current_value:
                complaint_label += f"\n\n📋 **القيمة الحالية:**\n```\n{current_value}\n```"
            await update.callback_query.edit_message_text(
                complaint_label,
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif 'DIAGNOSIS' in step_name:
            current_value = context.user_data.get("report_tmp", {}).get("diagnosis", "")
            if flow_type == 'final_consult':
                diagnosis_label = "🔬 **التشخيص النهائي**\n\nيرجى إدخال التشخيص النهائي:"
            elif flow_type == 'surgery_consult':
                diagnosis_label = "🔬 **التشخيص الطبي**\n\nيرجى إدخال التشخيص الطبي:"
            elif flow_type == 'emergency':
                diagnosis_label = "🔬 **التشخيص الطبي**\n\nيرجى إدخال التشخيص الطبي:"
            elif flow_type in ('followup', 'periodic_followup'):
                diagnosis_label = "🔬 **مراجعة / عودة دورية: التشخيص**\n\nأدخل التشخيص:"
            else:
                diagnosis_label = "🔬 **التشخيص**\n\nيرجى إدخال التشخيص:"
            if current_value:
                diagnosis_label += f"\n\n📋 **القيمة الحالية:**\n```\n{current_value}\n```"
            await update.callback_query.edit_message_text(
                diagnosis_label,
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif 'DECISION' in step_name:
            current_value = context.user_data.get("report_tmp", {}).get("decision", "")
            if flow_type == 'final_consult':
                decision_label = "📝 **تفاصيل قرار الطبيب**\n\nيرجى إدخال تفاصيل قرار الطبيب:"
            elif flow_type == 'surgery_consult':
                decision_label = "📝 **قرار الطبيب وتفاصيل العملية**\n\nيرجى إدخال قرار الطبيب وتفاصيل العملية المقترحة:"
            elif flow_type == 'emergency':
                decision_label = "📝 **قرار الطبيب وماذا تم للحالة في الطوارئ**\n\nيرجى إدخال قرار الطبيب وتفاصيل ما تم للحالة:"
            elif flow_type == 'followup':
                decision_label = "📝 **متابعة في الرقود: قرار الطبيب اليومي**\n\nأدخل قرار الطبيب اليومي:"
            elif flow_type == 'periodic_followup':
                decision_label = "📝 **مراجعة / عودة دورية: قرار الطبيب**\n\nأدخل قرار الطبيب:"
            else:
                decision_label = "📝 **قرار الطبيب**\n\nيرجى إدخال قرار الطبيب:"
            if current_value:
                decision_label += f"\n\n📋 **القيمة الحالية:**\n```\n{current_value}\n```"
            await update.callback_query.edit_message_text(
                decision_label,
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif 'TESTS' in step_name:
            current_value = context.user_data.get("report_tmp", {}).get("tests", "")
            if flow_type == 'surgery_consult':
                tests_label = "🔬 **الفحوصات والأشعة المطلوبة**\n\nيرجى إدخال الفحوصات والأشعة المطلوبة قبل العملية:\n(أو اكتب 'لا يوجد')"
            else:
                tests_label = "🔬 **الفحوصات المطلوبة**\n\nيرجى إدخال الفحوصات المطلوبة..."
            if current_value:
                tests_label += f"\n\n📋 **القيمة الحالية:**\n```\n{current_value}\n```"
            await update.callback_query.edit_message_text(
                tests_label,
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif 'NAME_EN' in step_name:
            if flow_type == 'surgery_consult':
                name_label = "🔤 **اسم العملية بالإنجليزي**\n\nيرجى إدخال اسم العملية بالإنجليزي:\nمثال: Laparoscopic Cholecystectomy"
            elif flow_type == 'discharge':
                name_label = "🔤 **اسم العملية بالإنجليزي**\n\nيرجى إدخال اسم العملية بالإنجليزي:"
            else:
                name_label = "🔤 **اسم العملية بالإنجليزي**\n\nيرجى إدخال اسم العملية بالإنجليزي:\nمثال: Appendectomy"
            await update.callback_query.edit_message_text(
                name_label,
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif 'DETAILS_AR' in step_name or 'OPERATION_DETAILS' in step_name:
            if flow_type == 'operation':
                details_label = "⚕️ **تفاصيل العملية التي تمت للحالة**\n\nيرجى إدخال تفاصيل العملية بالعربي:"
            elif flow_type == 'discharge':
                details_label = "⚕️ **تفاصيل العملية التي تمت للحالة**\n\nيرجى إدخال تفاصيل العملية:"
            else:
                details_label = "📝 **تفاصيل العملية**\n\nيرجى إدخال تفاصيل العملية بالعربي:"
            await update.callback_query.edit_message_text(
                details_label,
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif 'NOTES' in step_name:
            if flow_type == 'radiation_therapy':
                notes_label = "📝 **ملاحظات أو توصيات**\n\nيرجى إدخال أي ملاحظات أو توصيات خاصة بالجلسة:\n(اختياري - أرسل 'تخطي' للمتابعة)"
            elif flow_type == 'treatment_dialysis':
                notes_label = "📝 **قرار الطبيب**\n\nيرجى إدخال قرار الطبيب، أو اضغط الزر أدناه إذا لا يوجد:"
            else:
                notes_label = "📝 **ملاحظات**\n\nيرجى إدخال أي ملاحظات إضافية:\n(أو اكتب 'لا يوجد')"
            await update.callback_query.edit_message_text(
                notes_label,
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif step_name == 'FOLLOWUP_ROOM_FLOOR':
            if flow_type == 'periodic_followup':
                logger.info("🔄 FOLLOWUP_ROOM_FLOOR in periodic_followup flow - skipping to previous step")
                smart_nav = _get_smart_nav_manager()
                previous_step = smart_nav.get_previous_step(flow_type, target_step, context)
                if previous_step is not None:
                    context.user_data['_conversation_state'] = previous_step
                    return await execute_smart_state_action(previous_step, flow_type, update, context)
                else:
                    current_value = context.user_data.get("report_tmp", {}).get("decision", "")
                    message_text = "📝 **مراجعة / عودة دورية: قرار الطبيب**\n\nأدخل قرار الطبيب:"
                    if current_value:
                        message_text += f"\n\n📋 **القيمة الحالية:**\n```\n{current_value}\n```"
                    await update.callback_query.edit_message_text(
                        message_text,
                        reply_markup=_nav_buttons(show_back=True),
                        parse_mode="Markdown"
                    )
                    return FOLLOWUP_DECISION
            else:
                current_value = context.user_data.get("report_tmp", {}).get("room_number", "")
                message_text = "🏥 **متابعة في الرقود: رقم الغرفة والطابق**\n\nأدخل رقم الغرفة والطابق (مثال: غرفة 205 - الطابق الثاني):"
                if current_value:
                    message_text += f"\n\n📋 **القيمة الحالية:**\n```\n{current_value}\n```"
                # ⚠️ كان هنا ReplyKeyboardMarkup([["تخطي"]]) — و`edit_message_text`
                # لا يقبل إلا لوحة **مضمَّنة** (InlineKeyboardMarkup)، فكان يسقط
                # **دائماً** بـ`BadRequest: Inline keyboard expected` ويظهر
                # للمستخدم "❌ حدث خطأ في إعادة العرض" بدل الشاشة (رُصِد في تقرير
                # أخطاء 2026-08-18). لوحة "تخطي" تعمل فعلاً في المسار الأمامي
                # (flows/followup.py) لأنها تُرسَل عبر `reply_text` لا `edit_...`.
                # نص الرسالة أصلاً لا يذكر "تخطي"، فلا يفقد المستخدم شيئاً —
                # وأزرار التنقل المضمَّنة هي نفسها المستخدَمة في كل الفروع الشقيقة.
                await update.callback_query.edit_message_text(
                    message_text,
                    reply_markup=_nav_buttons(show_back=True),
                    parse_mode="Markdown"
                )
            return target_step

        elif 'ROOM' in step_name:
            if flow_type == 'admission':
                room_label = "🚪 **رقم الغرفة**\n\nيرجى إدخال رقم الغرفة:\n(أو اكتب 'لم يتم التحديد' إذا لم يتم تحديدها بعد)"
            elif flow_type == 'emergency':
                room_label = "🛏️ **رقم الغرفة والطابق**\n\nيرجى إدخال رقم الغرفة والطابق:"
            else:
                room_label = "🚪 **رقم الغرفة**\n\nيرجى إدخال رقم الغرفة:"
            await update.callback_query.edit_message_text(
                room_label,
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif 'REASON' in step_name and 'FOLLOWUP' not in step_name and 'RETURN' not in step_name and 'RESCHEDULE' not in step_name:
            if flow_type == 'admission':
                reason_label = "🛏️ **سبب الرقود**\n\nيرجى إدخال سبب رقود المريض:"
            else:
                reason_label = "📝 **السبب**\n\nيرجى إدخال السبب:"
            await update.callback_query.edit_message_text(
                reason_label,
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif 'RESCHEDULE_REASON' in step_name:
            from .flows.app_reschedule import reason_prompt
            context.user_data.setdefault("report_tmp", {}).pop("app_reschedule_cause", None)
            _txt, _kb = reason_prompt(context)
            await update.callback_query.edit_message_text(_txt, reply_markup=_kb, parse_mode="Markdown")
            return target_step

        elif 'SUCCESS_RATE' in step_name:
            await update.callback_query.edit_message_text(
                "📊 **نسبة نجاح العملية**\n\nيرجى إدخال نسبة نجاح العملية المتوقعة:\nمثال: 95%",
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif 'BENEFIT_RATE' in step_name:
            await update.callback_query.edit_message_text(
                "💡 **نسبة الاستفادة من العملية**\n\nيرجى إدخال نسبة الاستفادة المتوقعة من العملية:\nمثال: تحسن كامل، تحسن جزئي، تحسن طفيف",
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif 'RECOMMENDATIONS' in step_name:
            await update.callback_query.edit_message_text(
                "📝 **التوصيات الطبية**\n\nيرجى إدخال التوصيات الطبية:",
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif 'ADMISSION_TYPE' in step_name and flow_type == 'emergency':
            await update.callback_query.edit_message_text(
                "🏥 **أين تم الترقيد؟**",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("🏥 العناية المركزة", callback_data="emerg_admission:icu")],
                    [InlineKeyboardButton("🛏️ الرقود", callback_data="emerg_admission:ward")],
                    [InlineKeyboardButton("🔙 رجوع", callback_data="nav:back")],
                    [InlineKeyboardButton("❌ إلغاء", callback_data="nav:cancel")],
                ]),
                parse_mode="Markdown"
            )
            return target_step

        elif 'TYPE' in step_name and target_step != STATE_SELECT_ACTION_TYPE:
            if 'REHAB' in step_name:
                await update.callback_query.edit_message_text(
                    "🏃 **علاج طبيعي / أجهزة تعويضية**\n\nاختر النوع:",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton("🏃 علاج طبيعي", callback_data="rehab_type:physical_therapy")],
                        [InlineKeyboardButton("🦾 أجهزة تعويضية", callback_data="rehab_type:device")],
                        [InlineKeyboardButton("🔙 رجوع", callback_data="nav:back")],
                        [InlineKeyboardButton("❌ إلغاء", callback_data="nav:cancel")],
                    ]),
                    parse_mode="Markdown"
                )
            elif 'DISCHARGE' in step_name:
                await update.callback_query.edit_message_text(
                    "🏠 **خروج من المستشفى**\n\n"
                    "اختر نوع الخروج:",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton("🛏️ خروج بعد رقود طبي", callback_data="discharge_type:admission")],
                        [InlineKeyboardButton("⚕️ خروج بعد عملية", callback_data="discharge_type:operation")],
                        [InlineKeyboardButton("🔙 رجوع", callback_data="nav:back")],
                        [InlineKeyboardButton("❌ إلغاء", callback_data="nav:cancel")]
                    ]),
                    parse_mode="Markdown"
                )
            elif 'RADIOLOGY' in step_name:
                await update.callback_query.edit_message_text(
                    "🔬 **نوع الأشعة والفحوصات**\n\n"
                    "يرجى إدخال نوع الأشعة أو الفحوصات:",
                    reply_markup=_nav_buttons(show_back=True),
                    parse_mode="Markdown"
                )
            else:
                await update.callback_query.edit_message_text(
                    "📝 اختر النوع:",
                    reply_markup=_nav_buttons(show_back=True),
                    parse_mode="Markdown"
                )
            return target_step

        elif step_name == 'EMERGENCY_ADMISSION_NOTES':
            current_value = context.user_data.get("report_tmp", {}).get("admission_notes", "")
            message_text = "📝 **ملاحظات الرقود**\n\nيرجى توضيح ماذا تم وما هي خطة الرقود:"
            if current_value:
                message_text += f"\n\n📋 **القيمة الحالية:**\n```\n{current_value}\n```"
            await update.callback_query.edit_message_text(
                message_text,
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif step_name == 'EMERGENCY_OPERATION_DETAILS':
            current_value = context.user_data.get("report_tmp", {}).get("operation_details", "")
            message_text = "⚕️ **تفاصيل العملية**\n\nيرجى إدخال ماهي العملية التي تمت للحالة:"
            if current_value:
                message_text += f"\n\n📋 **القيمة الحالية:**\n```\n{current_value}\n```"
            await update.callback_query.edit_message_text(
                message_text,
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif 'STATUS' in step_name:
            await update.callback_query.edit_message_text(
                "🏥 **وضع الحالة**\n\nما هو وضع الحالة الآن؟",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("🏠 تم الخروج من الطوارئ", callback_data="emerg_status:discharged")],
                    [InlineKeyboardButton("🛏️ تم الترقيد", callback_data="emerg_status:admitted")],
                    [InlineKeyboardButton("⚕️ تم إجراء عملية", callback_data="emerg_status:operation")],
                    [InlineKeyboardButton("🔙 رجوع", callback_data="nav:back")],
                    [InlineKeyboardButton("❌ إلغاء", callback_data="nav:cancel")],
                ]),
                parse_mode="Markdown"
            )
            return target_step

        elif 'CONFIRM' in step_name:
            from .flows.shared import show_final_summary
            await show_final_summary(update.callback_query.message, context, flow_type)
            return target_step

        elif 'ADMISSION_SUMMARY' in step_name:
            await update.callback_query.edit_message_text(
                "📋 **أبرز ما تم للحالة أثناء الرقود**\n\nيرجى إدخال ملخص ما تم للحالة:",
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif 'THERAPY_DETAILS' in step_name:
            await update.callback_query.edit_message_text(
                "🏃 **تفاصيل جلسة العلاج الطبيعي**\n\nيرجى إدخال تفاصيل الجلسة:",
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif 'DEVICE_DETAILS' in step_name:
            await update.callback_query.edit_message_text(
                "🦾 **اسم الجهاز الذي تم توفيره مع التفاصيل**\n\nيرجى إدخال اسم الجهاز والتفاصيل:",
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif target_step == CHEMO_CYCLES_TOTAL:
            await update.callback_query.edit_message_text(
                "💉 **الكيماوي**\n\n🔄 **كم عدد الدورات العلاجية؟**\n\nمثال: 6",
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif target_step == CHEMO_CYCLES_UNIFORM_CHOICE:
            await update.callback_query.edit_message_text(
                "✅ تم الحفظ\n\n❓ **هل جميع الدورات تحتوي على نفس عدد الجلسات؟**",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("✅ نعم", callback_data="chemo_uniform:yes"),
                     InlineKeyboardButton("✏️ لا", callback_data="chemo_uniform:no")],
                    [InlineKeyboardButton("🔙 رجوع", callback_data="nav:back"),
                     InlineKeyboardButton("❌ إلغاء", callback_data="nav:cancel")],
                ]),
                parse_mode="Markdown"
            )
            return target_step

        elif target_step == CHEMO_CYCLES_UNIFORM_COUNT:
            await update.callback_query.edit_message_text(
                "📊 **كم عدد الجلسات في كل دورة؟**\n\nمثال: 3",
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif target_step == CHEMO_CYCLES_CUSTOM_ENTRY:
            rt = context.user_data.get("report_tmp", {})
            idx = rt.get("_chemo_custom_index", 1)
            total = rt.get("_chemo_total_cycles", 1)
            await update.callback_query.edit_message_text(
                f"✏️ **إدخال مستقل لكل دورة**\n\n📊 **كم عدد الجلسات في الدورة رقم {idx} من {total}؟**",
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif target_step == TREATMENT_PLAN_SETUP:
            # ⚠️ نفس نص الشاشة الأمامية (_start_simple_session_flow) حرفياً.
            # كان يعرض سؤال «كم عدد الجلسات الكلي؟» المُلغى منذ إزالة الخطة،
            # بتسمية لا تخصّ الكيماوي ⇒ بدا للمستخدم أنه رجع لغسيل الكلى.
            from .flows.treatment_sessions import TREATMENT_MEDICAL_ACTION
            from services.treatment_plan_service import unit_labels
            rt = context.user_data.get("report_tmp", {})
            flow = rt.get("current_flow") or ""
            treatment_key = flow[len("treatment_"):] if flow.startswith("treatment_") else rt.get("_treatment_key", "chemo")
            if treatment_key not in TREATMENT_MEDICAL_ACTION:
                treatment_key = rt.get("_treatment_key") if rt.get("_treatment_key") in TREATMENT_MEDICAL_ACTION else "chemo"
            _one, the, _pl = unit_labels(treatment_key)
            await update.callback_query.edit_message_text(
                f"💉 **{TREATMENT_MEDICAL_ACTION[treatment_key]}**\n\n"
                f"🔢 **رقم {the} الحالية؟**\n\n"
                "أدخل رقماً (مثال: 3):",
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif target_step == ONCOLOGY_DELIVERY_MODE:
            from .flows.oncology_multiselect import DELIVERY_MODE_TEXT, delivery_mode_markup
            await update.callback_query.edit_message_text(
                DELIVERY_MODE_TEXT, reply_markup=delivery_mode_markup(), parse_mode="Markdown"
            )
            return target_step

        elif target_step == TREATMENT_PLAN_DISPLAY:
            rt = context.user_data.get("report_tmp", {})
            summary = rt.get("treatment_plan_summary", "")
            await update.callback_query.edit_message_text(
                summary or "📋 **الخطة العلاجية**",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("✅ متابعة", callback_data="tp_display:continue"),
                     InlineKeyboardButton("✏️ تعديل الخطة", callback_data="tp_display:edit")],
                    [InlineKeyboardButton("🔢 إدخال رقم الجلسة الحالية", callback_data="tp_display:manual")],
                ]),
                parse_mode="Markdown"
            )
            return target_step

        elif target_step == TREATMENT_PLAN_EDIT_VALUE:
            await update.callback_query.edit_message_text(
                "✏️ **تعديل الخطة**\n\n📊 **العدد الكلي الجديد للجلسات؟**",
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif target_step == TREATMENT_PLAN_EDIT_REASON:
            await update.callback_query.edit_message_text(
                "✅ تم الحفظ\n\n✍️ **سبب التعديل** (اختياري)\n\nاكتب السبب، أو اضغط الزر أدناه للتخطي:",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("⏭️ بدون سبب", callback_data="tp_edit_reason_skip")],
                ]),
                parse_mode="Markdown"
            )
            return target_step

        elif target_step == TREATMENT_PLAN_MANUAL_SESSION:
            await update.callback_query.edit_message_text(
                "🔢 **إدخال رقم الجلسة الحالية**\n\nأدخل رقم الجلسة الحالية (مثال: 5):",
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif target_step == TREATMENT_DIALYSIS_SESSION:
            await update.callback_query.edit_message_text(
                "🔢 **رقم الجلسة الحالية**\n\nأدخل رقم الجلسة الحالية (مثال: 5):",
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif target_step == TREATMENT_CHEMO_SESSION_NUMBER:
            from .flows.oncology_plan import chemo_session_markup, chemo_session_text
            await update.callback_query.edit_message_text(
                chemo_session_text(context),
                reply_markup=chemo_session_markup(), parse_mode="Markdown"
            )
            return target_step

        elif target_step in _PLAN_STATES:
            from .flows.oncology_plan import render_for_back
            return await render_for_back(target_step, update.callback_query, context)

        elif target_step == TREATMENT_DIALYSIS_NEXT_DATE:
            from datetime import datetime as _datetime
            from .flows.treatment_sessions import _build_dialysis_next_date_markup
            report_tmp = context.user_data.get("report_tmp", {})
            now = _datetime.now()
            year = report_tmp.get("followup_calendar_year", now.year)
            month = report_tmp.get("followup_calendar_month", now.month)
            text, markup = _build_dialysis_next_date_markup(year, month)
            await update.callback_query.edit_message_text(text, reply_markup=markup, parse_mode="Markdown")
            return target_step

        elif target_step == TRANSPLANT_TYPE:
            from .flows.transplant import _type_keyboard, MEDICAL_ACTION_LABEL
            await update.callback_query.edit_message_text(
                f"🫁 **{MEDICAL_ACTION_LABEL}**\n\nاختر نوع الزراعة:",
                reply_markup=_type_keyboard(),
                parse_mode="Markdown"
            )
            return target_step

        elif target_step == TRANSPLANT_PARTY:
            from .flows.transplant import _party_keyboard, _PARTY_SCREEN_TEXT
            rt = context.user_data.get("report_tmp", {})
            selected = set(rt.get("_transplant_parties_selected") or [])
            await update.callback_query.edit_message_text(
                _PARTY_SCREEN_TEXT,
                reply_markup=_party_keyboard(selected),
                parse_mode="Markdown"
            )
            return target_step

        elif target_step == TRANSPLANT_DETAILS:
            await update.callback_query.edit_message_text(
                "📝 **تفاصيل المعاملة**\n\nيرجى إدخال تفاصيل المعاملة:",
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif target_step == ONCOLOGY_QUEUE_TOTAL:
            from .flows.oncology_multiselect import _QUEUE_TOTAL_PROMPTS
            rt = context.user_data.get("report_tmp", {})
            key = rt.get("_onc_current_type", "immuno")
            prompt = _QUEUE_TOTAL_PROMPTS.get(key, "📊 **كم عدد الجلسات الكلي؟**")
            await update.callback_query.edit_message_text(
                prompt,
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif target_step == ONCOLOGY_QUEUE_CURRENT:
            await update.callback_query.edit_message_text(
                "🔢 **رقم الجلسة الحالية؟**\n\n(إن كانت هذه أول جلسة أدخل 1)",
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif target_step == ONCOLOGY_QUEUE_CHEMO_SESSION:
            from .flows.oncology_plan import chemo_session_markup, chemo_session_text
            await update.callback_query.edit_message_text(
                chemo_session_text(context),
                reply_markup=chemo_session_markup(), parse_mode="Markdown"
            )
            return target_step

        elif target_step == ONCOLOGY_DELIVERY_DAYS:
            await update.callback_query.edit_message_text(
                "🛏️ رقود — كم عدد الأيام المتوقعة؟",
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        # ── جلسة إشعاعي: الشاشات ذات المحتوى الخاص ────────────────────────
        elif target_step == RADIATION_THERAPY_TYPE:
            await update.callback_query.edit_message_text(
                "☢️ **نوع الإشعاعي**\n\n"
                "يرجى إدخال نوع العلاج الإشعاعي:\n"
                "(مثال: External Beam Radiation, Brachytherapy, IMRT, إلخ)",
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif target_step == RADIATION_THERAPY_SESSION_NUMBER:
            await update.callback_query.edit_message_text(
                "🔢 **عدد الجلسات الكلي**\n\n"
                "يرجى إدخال العدد الكلي لجلسات العلاج الإشعاعي:",
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif target_step == RADIATION_THERAPY_REMAINING:
            await update.callback_query.edit_message_text(
                "🔢 **العدد الكلي الجديد**\n\n"
                "يرجى إدخال العدد الكلي الجديد للجلسات:",
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif target_step == RADIATION_THERAPY_EDIT_REASON:
            # نفس شاشة handle_radiation_therapy_remaining — زر التخطي جزء
            # أصيل منها، فبدونه يعلق المستخدم بلا مخرج عند الرجوع إليها.
            await update.callback_query.edit_message_text(
                "✍️ **سبب التعديل** (اختياري)\n\n"
                "اكتب السبب، أو اضغط الزر أدناه للتخطي:",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("⏭️ بدون سبب", callback_data="rad_edit_reason_skip")],
                ]),
                parse_mode="Markdown"
            )
            return target_step

        # ── المناظير: الشاشات ذات المحتوى الخاص ───────────────────────────
        elif target_step == ENDOSCOPY_TYPE:
            from .flows.endoscopy import ENDOSCOPY_TYPES
            rows = [[InlineKeyboardButton(label, callback_data=f"endo_type:{code}")]
                    for code, label in ENDOSCOPY_TYPES]
            rows.append([
                InlineKeyboardButton("🔙 رجوع", callback_data="nav:back"),
                InlineKeyboardButton("❌ إلغاء", callback_data="nav:cancel"),
            ])
            await update.callback_query.edit_message_text(
                "🔬 **نوع المنظار**\n\nاختر نوع المنظار:",
                reply_markup=InlineKeyboardMarkup(rows),
                parse_mode="Markdown"
            )
            return target_step

        elif target_step == ENDOSCOPY_RESULT:
            await update.callback_query.edit_message_text(
                "📋 **نتيجة المنظار / خطة الطبيب**\n\n"
                "اكتب النتيجة أو خطة الطبيب (مثال: المنظار طبيعي، يحتاج عملية، "
                "أخذ خزعة، مراجعة بعد أسبوع، علاج دوائي...):",
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif target_step == ENDOSCOPY_PROCEDURES:
            # ⚠️ يُعاد بناء الشاشة عبر _build_procedures_keyboard بالاختيارات
            # المحفوظة، لا بلوحة فارغة — الرجوع لهذه الخطوة يجب أن يُبقي ما
            # أشّر عليه المستخدم قبل خروجه منها.
            from .flows.endoscopy import _build_procedures_keyboard
            rt = context.user_data.get("report_tmp", {})
            selected = rt.get("_endoscopy_selected") or []
            await update.callback_query.edit_message_text(
                "🔧 **الإجراءات التي تمت أثناء المنظار**\n\n"
                "اختر كل ما تم (يمكن اختيار أكثر من إجراء)، ثم اضغط **✅ متابعة**.\n"
                "إن لم يُجرَ أي إجراء، اضغط **✅ متابعة** مباشرة (منظار تشخيصي).",
                reply_markup=_build_procedures_keyboard(selected),
                parse_mode="Markdown"
            )
            return target_step

        elif target_step == ENDOSCOPY_PROCEDURES_OTHER:
            await update.callback_query.edit_message_text(
                "✍️ **إجراء آخر**\n\nاكتب الإجراء الذي تم (أو الإجراءات الإضافية):",
                reply_markup=_nav_buttons(show_back=True),
                parse_mode="Markdown"
            )
            return target_step

        elif target_step in (ANESTHESIA_TESTS, ANESTHESIA_FOLLOWUP_ASK):
            from .flows import anesthesia_consult as an
            text, keyboard = (
                (an.TESTS_TEXT, an.tests_keyboard()) if target_step == ANESTHESIA_TESTS
                else (an.FOLLOWUP_ASK_TEXT, an.followup_ask_keyboard())
            )
            await update.callback_query.edit_message_text(text, reply_markup=keyboard, parse_mode="Markdown")
            return target_step

        elif target_step == "MEDICAL_REPORT_ASK":
            # ✅ بوابة موحّدة بثلاث حالات (مصدر واحد مشترَك، بلا زر "تخطي")
            from .flows.shared import build_medical_report_gate_keyboard
            context.user_data["_conversation_state"] = "MEDICAL_REPORT_ASK"
            await update.callback_query.edit_message_text(
                "📎 **هل يوجد تقرير طبي؟**\n\n"
                "• ✅ يوجد تقرير طبي\n• 🟡 لم يجهز بعد\n• ❌ لا يوجد تقرير",
                reply_markup=build_medical_report_gate_keyboard(),
                parse_mode="Markdown",
            )
            return "MEDICAL_REPORT_ASK"

        else:
            logger.warning(f"⚠️ Unknown target step: {target_step}")
            await update.callback_query.edit_message_text(
                f"⚠️ خطأ في التنقل\n\nيرجى المحاولة مرة أخرى",
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton("🔙 رجوع", callback_data="nav:back"),
                    InlineKeyboardButton("❌ إلغاء", callback_data="nav:cancel")
                ]])
            )
            return target_step

    except Exception as e:
        logger.error(f"❌ Error in execute_smart_state_action: {e}", exc_info=True)
        try:
            await update.callback_query.edit_message_text(
                "❌ حدث خطأ في إعادة العرض\n\nيرجى المحاولة مرة أخرى",
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton("🔙 رجوع", callback_data="nav:back"),
                    InlineKeyboardButton("❌ إلغاء", callback_data="nav:cancel")
                ]])
            )
        except Exception:
            logger.debug("تم تجاهل استثناء في execute_smart_state_action", exc_info=True)
        return target_step


__all__ = ['execute_smart_state_action']
