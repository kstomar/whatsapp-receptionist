export type Language = "en" | "hi" | "hinglish";
export type User = { id: number; email: string; name: string; role: "owner" | "staff"; is_active: boolean };
export type Business = {
  name: string; description: string; business_type: "general" | "medical"; address: string; latitude: number | null; longitude: number | null; maps_url: string;
  phone: string; email: string; website: string; timezone: string; currency: string; tone: string; greeting: string; languages: Language[];
  default_language: Language; ai_enabled: boolean; default_duration_minutes: number; slot_step_minutes: number; buffer_minutes: number;
  min_notice_minutes: number; max_advance_days: number; reminder_hours: number[]; reminder_template: string; escalation_keywords: string[];
  escalate_on_complaint: boolean; max_failed_answers: number; hourly_message_limit: number; emergency_number: string; has_logo: boolean;
};
export type Customer = {
  id: number; label: string; name: string; profile_name: string; phone: string | null; email: string; notes: string; language: string;
  opt_in_status: "unknown" | "opted_in" | "opted_out"; opt_in_source: string; opt_in_at: string | null; opted_out_at: string | null; created_at: string;
};
export type Conversation = {
  id: number; customer: Customer; mode: "bot" | "human"; handoff_reason: string; assigned_to: string | null; last_message_at: string | null; unread_count: number;
  summary: string; summarised_at: string | null; window_open: boolean; preview?: string; handoffs?: { id: number; reason: string; started_at: string; ended_at: string | null }[];
};
export type Option = { id: string; title: string; description?: string };
export type Message = {
  id: number; direction: "in" | "out"; sender: "customer" | "bot" | "staff" | "system"; type: string; body: string; payload: { options?: Option[]; button?: string };
  media_mime: string; media_name: string; media_text: string; has_media: boolean; language: string; intent: string;
  sources: { source_id: number; title: string }[]; status: string; error: string; created_at: string;
};
export type Service = {
  id: number; name: string; description: string; aliases: string[]; price_type: "fixed" | "from" | "range" | "free" | "on_request"; price_min: number | null; price_max: number | null;
  price_approved: boolean; duration_minutes: number | null; is_bookable: boolean; is_active: boolean;
};
export type Hours = { weekday: number; start_time: string; end_time: string };
export type Staff = {
  id: number; name: string; title: string; is_active: boolean; google_calendar_id: string; service_ids: number[]; hours: Hours[];
  time_off: { starts_at: string; ends_at: string; reason: string }[];
};
export type Appointment = {
  id: number; customer: Customer; customer_id: number; service_id: number; staff_id: number; service: string; staff: string; starts_at: string; ends_at: string;
  status: "booked" | "cancelled" | "completed" | "no_show"; source: string; notes: string; calendar_error: string;
};
export type Lead = {
  id: number; customer: Customer; service: string | null; status: "new" | "contacted" | "qualified" | "won" | "lost"; requirement: string; preferred_time: string; budget: string;
  notes: string; crm_error: string; created_at: string; updated_at: string;
};
export type Template = {
  id: number; name: string; language: string; category: string; body: string; example: string[]; status: string; error: string; variables: number;
};
export type Source = { id: number; kind: string; title: string; reference: string; status: string; error: string; chunk_count: number; preview: string; updated_at: string };
export type Faq = { id: number; question: string; answer: string; is_active: boolean };
export type Integration = { key: string; config: Record<string, string | number | boolean>; secrets: Record<string, boolean> };
