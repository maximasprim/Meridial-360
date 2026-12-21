// Mirrors apps/api/app/modules/*/schemas.py exactly - kept hand-written
// rather than codegen'd since the backend is the single source of truth
// and this slice only needs a handful of response shapes.

export interface Organization {
  id: string;
  name: string;
  slug: string;
  currency: string;
  timezone: string;
}

export interface UserMe {
  id: string;
  organization_id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  roles: { id: string; name: string }[];
}

export interface MeResponse {
  user: UserMe;
  organization: Organization;
  permissions: string[];
  idle_timeout_minutes?: number;   // 0 / missing = no inactivity sign-out
}

export interface TokenPair {
  access_token: string;
  refresh_token: string;
  token_type: string;
}

export interface DashboardSummary {
  total_animals: number;
  active_animals: number;
  herd_value: string;
  animals_for_sale: number;
  animals_reserved: number;
  animals_sold: number;
  todays_milk_liters: string;
  inventory_value: string;
  monthly_revenue: string;
  monthly_expenses: string;
  estimated_monthly_profit: string;
  low_stock_item_count: number;
  vaccinations_due_count: number;
  total_crop_plantings: number;
  active_crop_plantings: number;
  crop_planting_value: string;
  low_stock_crop_listing_count: number;
  finance_period?: "month" | "cycle";
  herd_value_estimated?: boolean;
  herd_value_basis?: string | null;
}

export interface Animal {
  id: string;
  organization_id: string;
  farm_id: string;
  location_id: string | null;
  dam_id: string | null;
  sire_id: string | null;
  animal_number: string;
  ear_tag: string | null;
  rfid: string | null;
  species: string;
  breed: string | null;
  category: string | null;
  sex: string;
  name: string | null;
  date_of_birth: string | null;
  acquisition_date: string;
  acquisition_method: string;
  acquisition_cost: string;
  current_value: string | null;
  expected_sale_price: string | null;
  current_weight: string | null;
  target_weight: string | null;
  status: string;
  health_status: string;
  reproductive_status: string | null;
  notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface AnimalEvent {
  id: string;
  event_type: string;
  event_at: string;
  data: Record<string, unknown> | null;
  created_at: string;
}

export interface Location {
  id: string;
  branch_id: string;
  name: string;
  location_type: string;
}

export interface Branch {
  id: string;
  farm_id: string;
  name: string;
  locations: Location[];
}

export interface CropPlanting {
  id: string;
  organization_id: string;
  farm_id: string;
  location_id: string | null;
  planting_number: string;
  crop_type: string;
  variety: string | null;
  is_perennial: boolean;
  area_size: string | null;
  area_unit: string;
  planting_date: string;
  planting_method: string | null;
  expected_harvest_date: string | null;
  acquisition_cost: string;
  current_value: string | null;
  expected_yield: string | null;
  yield_unit: string | null;
  status: string;
  health_status: string;
  source: string | null;
  supplier: string | null;
  notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface CropEvent {
  id: string;
  event_type: string;
  event_at: string;
  data: Record<string, unknown> | null;
  created_at: string;
}

export interface HarvestRecord {
  id: string;
  quantity: string;
  unit: string;
  quality_grade: string | null;
  harvested_at: string;
  notes: string | null;
  cumulative_yield: string | null;
}

export interface CropPlantingProfitability {
  planting_id: string;
  acquisition_cost: string;
  input_cost: string;
  labor_cost: string;
  other_cost: string;
  total_investment: string;
  total_harvested_value: string | null;
  current_value: string | null;
  // Added with crop sales and costs (optional so older responses still type-check)
  revenue_web?: string;
  revenue_direct?: string;
  total_revenue?: string;
  profit?: string | null;
  quantity_harvested?: string;
  stock_on_hand?: string;
}

export interface CatalogEntry {
  code: string;
  label: string;
}

export interface SpeciesCatalogEntry extends CatalogEntry {
  suggested_categories: string[];
}

export interface CropTypeCatalogEntry extends CatalogEntry {
  category: string;
  is_perennial: boolean;
  typical_yield_unit: string;
}

export interface EffectiveCatalog {
  livestock_enabled: boolean;
  crops_enabled: boolean;
  species: SpeciesCatalogEntry[];
  crop_types: CropTypeCatalogEntry[];
  /** Sidebar paths a platform admin has hidden for this organization (absent/empty = none). */
  hidden_menus?: string[];
}

export interface Farm {
  id: string;
  organization_id: string;
  name: string;
  county: string | null;
  address: string | null;
  branches: Branch[];
}

export interface HealthRecord {
  id: string;
  animal_id: string;
  record_type: string;
  title: string;
  description: string | null;
  diagnosis: string | null;
  medication: string | null;
  dosage: string | null;
  administered_by: string | null;
  cost: string | null;
  performed_at: string;
  follow_up_date: string | null;
  follow_up_completed: boolean;
  created_at: string;
}

export interface WeightRecord {
  id: string;
  weight_kg: string;
  recorded_at: string;
  notes: string | null;
  average_daily_gain: string | null;
}

export interface Movement {
  id: string;
  from_location_id: string | null;
  to_location_id: string;
  moved_at: string;
  reason: string | null;
  notes: string | null;
}

export interface Customer {
  id: string;
  organization_id: string;
  name: string;
  phone: string | null;
  email: string | null;
  location: string | null;
  customer_type: string;
  notes: string | null;
  created_at: string;
}

export interface Listing {
  id: string;
  animal_id: string | null;
  crop_planting_id: string | null;
  asset_id?: string | null;
  slug: string;
  title: string;
  description: string | null;
  pricing_type: string;
  price: string | null;
  unit: string | null;
  low_stock_threshold: string | null;
  featured: boolean;
  is_active: boolean;
  created_at: string;
  // photo summary (GET /listings only; absent/0 elsewhere)
  cover_image_id?: string | null;
  cover_thumb_url?: string | null;
  image_count?: number;
}

export interface ListingImage {
  id: string;
  position: number;
  width: number;
  height: number;
  size_bytes: number;
  content_type: string;
  // direct CDN links when the photo lives in a storage bucket (null = served by the API)
  url?: string | null;
  thumb_url?: string | null;
}

export interface Inquiry {
  id: string;
  name: string;
  email: string | null;
  phone: string | null;
  message: string;
  listing_slug: string | null;
  status: "new" | "read" | "replied" | "archived";
  created_at: string;
}

export interface InquirySummary {
  new: number;
  read: number;
  replied: number;
  archived: number;
}

export interface OrderItem {
  id: string;
  animal_id: string | null;
  crop_planting_id: string | null;
  asset_id?: string | null;
  quantity: string;
  price: string;
}

export interface OrderStatusEvent {
  id: string;
  from_status: string | null;
  to_status: string;
  reason: string | null;
  changed_by: string | null;
  changed_at: string;
}

export interface Order {
  id: string;
  customer_id: string;
  status: string;
  delivery_option: string;
  delivery_address: string | null;
  total_amount: string;
  notes: string | null;
  created_at: string;
  items: OrderItem[];
  status_events: OrderStatusEvent[];
}

export interface InventoryItem {
  id: string;
  organization_id: string;
  farm_id: string | null;
  name: string;
  category: string;
  unit: string;
  reorder_level: string;
  allow_negative_stock: boolean;
  notes: string | null;
  current_stock: string;
}

export interface StockMovement {
  id: string;
  item_id: string;
  movement_type: string;
  quantity: string;
  unit_cost: string | null;
  batch_number: string | null;
  expiry_date: string | null;
  animal_id: string | null;
  reference: string | null;
  notes: string | null;
  moved_at: string;
}

export interface FinanceTransaction {
  id: string;
  transaction_type: string;
  category: string;
  amount: string;
  currency: string;
  reference_type: string | null;
  reference_id: string | null;
  description: string | null;
  transaction_date: string;
  created_at: string;
  production_cycle_id?: string | null;
  effective_cycle_id?: string | null;
  // Set on the expense of stock that was used up; the cost may be an unconfirmed FIFO estimate.
  stock_movement_id?: string | null;
  cost_estimated?: boolean;
  cost_reviewed?: boolean;
}

export interface FinanceSummary {
  start_date: string;
  end_date: string;
  total_income: string;
  total_expense: string;
  net_income: string;
  income_by_category: Record<string, string>;
  expense_by_category: Record<string, string>;
  /** Part of total_expense that still rests on an unconfirmed stock-cost estimate. */
  estimated_expense?: string;
  /** Assets kept for years. By default a purchase is not an expense: expense_by_category carries "depreciation" and
   *  "asset_book_value_sold" instead. capital_purchases / asset_sale_proceeds are for information. investments_as_expenses is true
   *  when the old way (a purchase counted in full) was asked for, or the summary is filtered by production cycle. */
  capital_purchases?: string;
  asset_sale_proceeds?: string;
  investments_as_expenses?: boolean;
}

export interface AnimalProfitabilityDetail {
  animal_id: string;
  animal_number: string;
  species: string;
  status: string;
  acquisition_cost: string;
  feed_cost: string;
  health_cost: string;
  total_investment: string;
  sale_price: string | null;
  expected_sale_price: string | null;
  profit: string | null;
  is_actual: boolean;
}

export interface ProfitabilityReport {
  animals: AnimalProfitabilityDetail[];
  most_profitable: AnimalProfitabilityDetail[];
  least_profitable: AnimalProfitabilityDetail[];
  average_profit: string | null;
}

export interface PregnancyCheck {
  id: string;
  check_date: string;
  result: string;
  notes: string | null;
  created_at: string;
}

export interface BreedingRecord {
  id: string;
  dam_id: string;
  sire_id: string | null;
  sire_external: string | null;
  method: string;
  mating_date: string;
  expected_delivery_date: string | null;
  pregnancy_status: string;
  actual_delivery_date: string | null;
  offspring_count: number | null;
  notes: string | null;
  created_at: string;
  pregnancy_checks: PregnancyCheck[];
}

export interface LactationCycle {
  id: string;
  animal_id: string;
  start_date: string;
  end_date: string | null;
  is_active: boolean;
}

export interface MilkRecord {
  id: string;
  animal_id: string;
  lactation_cycle_id: string | null;
  production_date: string;
  session: string;
  quantity_liters: string;
  rejected: boolean;
  rejection_reason: string | null;
  created_at: string;
}

export interface PublicListing {
  slug: string;
  title: string;
  description: string | null;
  pricing_type: string;
  price: string | null;
  listing_kind: "animal" | "crop_produce" | "asset";
  featured: boolean;
  county: string | null;
  // animal-only (listing_kind === "animal")
  species: string | null;
  breed: string | null;
  sex: string | null;
  date_of_birth: string | null;
  current_weight: string | null;
  health_status: string | null;
  // crop-only (listing_kind === "crop_produce")
  crop_type: string | null;
  variety: string | null;
  unit: string | null;
  quantity_available: string | null;
  is_perennial: boolean | null;
  // asset-only (listing_kind === "asset"): never the asset's cost, value or serial number
  asset_category?: string | null;
  asset_type?: string | null;
  asset_condition?: string | null;
  // photos, cover first; empty/absent when the farm has not uploaded any
  images?: { id: string; url?: string | null; thumb_url?: string | null }[];
}

export interface PublicFarmProfile {
  farm_name: string;
  tagline: string | null;
  farm_story: string | null;
  logo_url: string | null;
  address: string | null;
  county: string | null;
  phone: string | null;
  email: string | null;
  website: string | null;
  established_year: number | null;
  hero_layout?: "classic" | "focus" | null;
}

export interface PublicOrderConfirmation {
  order_id: string;
  status: string;
  total_amount: string;
  delivery_option: string;
  items: { listing_title: string; quantity: string; price: string }[];
  customer_email: string;
}

export interface PublicTestimonial {
  customer_name: string;
  quote: string;
  rating: number | null;
}

export interface PublicBlogPostSummary {
  slug: string;
  title: string;
  excerpt: string | null;
  cover_image_url: string | null;
  author_name: string | null;
  published_at: string | null;
}

export interface PublicBlogPostDetail extends PublicBlogPostSummary {
  body: string;
  seo_title: string | null;
  seo_description: string | null;
}

export interface PublicFAQ {
  question: string;
  answer: string;
  category: string | null;
}

// --- Procurement (Phase 12) ---

export interface Supplier {
  id: string;
  organization_id: string;
  name: string;
  contact_person: string | null;
  phone: string | null;
  email: string | null;
  address: string | null;
  tax_pin: string | null;
  products_supplied: string | null;
  payment_terms: string | null;
  is_active: boolean;
  notes: string | null;
  created_at: string;
}

export interface PurchaseOrderItem {
  id: string;
  inventory_item_id: string | null;
  description: string;
  quantity: string;
  unit_cost: string;
  expense_category?: string | null;
}

export interface PurchaseOrderStatusEvent {
  from_status: string | null;
  to_status: string;
  reason: string | null;
  changed_by: string | null;
  changed_at: string;
}

export interface PurchaseOrder {
  id: string;
  organization_id: string;
  supplier_id: string;
  po_number: string;
  status: string;
  order_date: string | null;
  expected_delivery_date: string | null;
  notes: string | null;
  requested_by: string | null;
  approved_by: string | null;
  total_amount: string;
  items: PurchaseOrderItem[];
  created_at: string;
  production_cycle_id?: string | null;
  paid_on?: string | null;
  payment_method?: string | null;
  payment_reference?: string | null;
  finance_recorded?: boolean;
  finance_amount?: string;
}

export interface PurchaseOrderDetail extends PurchaseOrder {
  status_history: PurchaseOrderStatusEvent[];
}

// --- Employees (Phase 13) ---

export interface EmployeeStatusEvent {
  from_status: string | null;
  to_status: string;
  reason: string | null;
  changed_by: string | null;
  changed_at: string;
}

export interface Employee {
  id: string;
  organization_id: string;
  user_id: string | null;
  employee_number: string;
  full_name: string;
  phone: string | null;
  email: string | null;
  department: string | null;
  job_title: string | null;
  employment_type: string;
  employment_status: string;
  assigned_farm_id: string | null;
  assigned_location_id: string | null;
  hire_date: string | null;
  termination_date: string | null;
  notes: string | null;
  created_at: string;
  has_photo?: boolean;
  photo_updated_at?: string | null;
}

export interface EmployeeContact {
  id: string;
  employee_id: string;
  contact_type: string;            // next_of_kin | emergency_contact | dependant
  full_name: string;
  relationship: string | null;
  phone: string | null;
  alternative_phone: string | null;
  email: string | null;
  address: string | null;
  national_id_number: string | null;
  date_of_birth: string | null;
  is_primary: boolean;
  notes: string | null;
}

export interface EmployeeDocument {
  id: string;
  employee_id: string;
  document_type: string;
  title: string;
  document_number: string | null;
  issue_date: string | null;
  expiry_date: string | null;
  notes: string | null;
  has_file?: boolean;
  file_name?: string | null;
  file_content_type?: string | null;
  file_size?: number | null;
  file_uploaded_at?: string | null;
}

/** Bio-data held on the full employee record (not sent in the list view). */
export interface EmployeeProfile {
  date_of_birth?: string | null;
  gender?: string | null;
  marital_status?: string | null;
  nationality?: string | null;
  blood_group?: string | null;
  education_level?: string | null;
  skills?: string | null;
  national_id_number?: string | null;
  passport_number?: string | null;
  tax_pin?: string | null;
  social_security_number?: string | null;
  health_insurance_number?: string | null;
  alternative_phone?: string | null;
  residential_address?: string | null;
  postal_address?: string | null;
  county?: string | null;
  probation_end_date?: string | null;
  contract_end_date?: string | null;
  reports_to_id?: string | null;
  basic_pay?: string | null;
  pay_frequency?: string | null;
  payment_method?: string | null;
  bank_name?: string | null;
  bank_branch?: string | null;
  bank_account_name?: string | null;
  bank_account_number?: string | null;
  mobile_money_number?: string | null;
  statutory_deductions?: boolean;
}

export interface EmployeeDetail extends Employee, EmployeeProfile {
  status_history: EmployeeStatusEvent[];
  contacts?: EmployeeContact[];
  documents?: EmployeeDocument[];
  reports_to_name?: string | null;
  profile_completeness?: number;
  profile_missing?: string[];
}

export interface WorkShift {
  id: string;
  employee_id: string;
  shift_date: string;
  start_time: string | null;
  end_time: string | null;
  location_id: string | null;
  notes: string | null;
}

// --- Assets (Phase 14) ---

export interface MaintenanceRecord {
  id: string;
  asset_id: string;
  maintenance_type: string;
  maintenance_date: string;
  description: string;
  cost: string | null;
  performed_by: string | null;
  next_due_date: string | null;
}

export interface Asset {
  id: string;
  organization_id: string;
  asset_number: string;
  name: string;
  asset_type: string;
  category?: string;
  disposed_on?: string | null;
  disposal_method?: string | null;
  disposal_proceeds?: string | null;
  disposal_book_value?: string | null;
  disposal_gain_loss?: string | null;
  disposal_notes?: string | null;
  purchase_recorded_at?: string | null;
  purchase_recorded_amount?: string | null;
  serial_number: string | null;
  status: string;
  condition: string;
  acquisition_date: string | null;
  acquisition_cost: string | null;
  useful_life_years: number | null;
  salvage_value: string | null;
  warranty_expiry: string | null;
  assigned_farm_id: string | null;
  assigned_location_id: string | null;
  supplier_id: string | null;
  notes: string | null;
  created_at: string;
  current_value: string | null;
  total_maintenance_cost: string;
}

export interface AssetDetail extends Asset {
  maintenance_records: MaintenanceRecord[];
}

// --- Customer accounts (Phase 15) ---

export interface MyAccount {
  user_id: string;
  customer_id: string;
  full_name: string;
  email: string;
  phone: string | null;
  location: string | null;
  customer_type: string;
  created_at: string;
}

export interface MyOrder {
  id: string;
  status: string;
  total_amount: string;
  delivery_option: string | null;
  created_at: string;
  items: { animal_id: string; price: string }[];
}

export interface MyInvoice {
  invoice_number: string;
  subtotal: string;
  tax_amount: string;
  total: string;
  issued_at: string;
}

export interface MyPayment {
  provider: string;
  amount: string;
  status: string;
  initiated_at: string;
  completed_at: string | null;
}

export interface MyOrderDetail extends MyOrder {
  invoice: MyInvoice | null;
  payments: MyPayment[];
}

// --- Search (Phase 18) ---

export interface SearchResult {
  type: string;
  id: string;
  label: string;
  subtitle: string | null;
}

// --- Bulk import (Phase 19) ---

export interface BulkImportResult {
  dry_run: boolean;
  total_rows: number;
  valid_rows: number;
  imported: number;
  errors: { row: number; error: string }[];
}

// --- Inventory valuation (Phase 23) ---

export interface ValuationRow {
  item_id: string;
  item_name: string;
  category?: string | null;
  unit: string;
  quantity_on_hand: string;
  priced_quantity: string;
  avg_unit_cost: string | null;
  total_value: string;
}

// --- Organization settings (Phase 22) ---

export interface OrganizationSettings {
  id: string;
  name: string;
  slug: string;
  currency: string;
  timezone: string;
  invoice_prefix: string;
  po_prefix: string;
  employee_prefix: string;
  asset_prefix: string;
  tax_rate: string;
  default_weight_unit: string;
  default_volume_unit: string;
}

// --- QR / public animal profile (Phase 21) ---

export interface AnimalQRProfile {
  animal_number: string;
  species: string;
  breed: string | null;
  sex: string;
  health_status: string;
  farm_name: string;
  is_for_sale: boolean;
  listing_slug: string | null;
  organization_name?: string | null;
  logo_url?: string | null;
  shop_enabled?: boolean;
  photo_url?: string | null;
  current_weight?: string | number | null;
  date_of_birth?: string | null;
}

// --- Invoices ---

export interface Invoice {
  id: string;
  order_id: string;
  customer_id: string;
  invoice_number: string;
  subtotal: string;
  tax_amount: string;
  total: string;
  issued_at: string;
}

export interface PublicBanner {
  title: string;
  image_url: string;
  link_url: string | null;
}

// --- Roles ---
export interface Role {
  id: string;
  name: string;
}

// --- Reservations ---
export interface Reservation {
  id: string;
  animal_id: string;
  customer_id: string;
  reservation_date: string;
  expiry_date: string;
  deposit_amount: string | null;
  status: string;
  notes: string | null;
  created_at: string;
}

// --- In-app notifications ---
export interface AppNotification {
  id: string;
  category: string;
  title: string;
  body: string;
  related_entity_type: string | null;
  related_entity_id: string | null;
  is_read: boolean;
  created_at: string;
}

// --- CMS ---
export interface FarmProfile {
  farm_name: string;
  tagline: string | null;
  farm_story: string | null;
  logo_url: string | null;
  address: string | null;
  county: string | null;
  phone: string | null;
  email: string | null;
  website: string | null;
  established_year: number | null;
  hero_layout?: "classic" | "focus" | null;
  tag_show_photo?: boolean;
  tag_show_weight?: boolean;
  tag_show_birth_date?: boolean;
}

export interface Testimonial {
  id: string;
  customer_name: string;
  quote: string;
  rating: number | null;
  is_published: boolean;
  is_featured: boolean;
  sort_order: number;
}

export interface BlogPost {
  id: string;
  slug: string;
  title: string;
  excerpt: string | null;
  body: string;
  cover_image_url: string | null;
  author_name: string | null;
  is_published: boolean;
  published_at: string | null;
  seo_title: string | null;
  seo_description: string | null;
  created_at: string;
}

export interface FAQ {
  id: string;
  question: string;
  answer: string;
  category: string | null;
  sort_order: number;
  is_published: boolean;
}

/** Result of POST /api/v1/cms/images (a logo/banner uploaded from the device). */
export interface SiteImageUpload {
  id: string;
  kind: "logo" | "banner";
  width: number;
  height: number;
  size_bytes: number;
  url: string | null;
}

export interface Banner {
  id: string;
  title: string;
  image_url: string;
  link_url: string | null;
  sort_order: number;
  is_active: boolean;
  starts_at: string | null;
  ends_at: string | null;
}

// --- Profitability report ---
export interface AnimalProfitabilityDetail {
  animal_id: string;
  animal_number: string;
  species: string;
  status: string;
  acquisition_cost: string;
  feed_cost: string;
  health_cost: string;
  total_investment: string;
  sale_price: string | null;
  expected_sale_price: string | null;
  profit: string | null;
  is_actual: boolean;
  // Added for sales made outside the web shop (feedlot module). Optional so older
  // API responses still type-check.
  overhead_cost?: string;
  sale_channel?: "web" | "feedlot" | null;
  outcome?: "sold" | "culled" | "died" | "active";
  estimate_source?: "expected_sale_price" | "feedlot_projection" | "sale_price_missing" | null;
  intake_batch?: number | null;
  sale_batch?: number | null;
  exit_date?: string | null;
  entry_weight_kg?: string | null;
  end_weight_kg?: string | null;
  weight_gain_kg?: string | null;
  days_on_farm?: number | null;
  avg_daily_gain_kg?: string | null;
  price_per_kg?: string | null;
  breakeven_price_per_kg?: string | null;
}

export interface ProfitabilityChannelTotals {
  channel: "web" | "feedlot";
  head: number;
  revenue: string;
  cost: string;
  profit: string;
}

export interface ProfitabilityTotals {
  head_sold: number;
  head_culled: number;
  head_died: number;
  head_active: number;
  realised_revenue: string;
  realised_cost: string;
  realised_profit: string;
  loss_from_culled_died: string;
  by_channel: ProfitabilityChannelTotals[];
}

export interface ProfitabilityReport {
  start_date: string | null;
  end_date: string | null;
  animals: AnimalProfitabilityDetail[];
  most_profitable: AnimalProfitabilityDetail[];
  least_profitable: AnimalProfitabilityDetail[];
  average_profit: string | null;
  totals?: ProfitabilityTotals | null;
}

export interface ProfitLine {
  category: string;
  label: string;
  amount: string;
  note: string | null;
}

export interface AnimalProfitabilityBreakdown {
  summary: AnimalProfitabilityDetail;
  costs: ProfitLine[];
  returns: ProfitLine[];
  total_cost: string;
  total_return: string;
  net: string | null;
  net_is_actual: boolean;
  reason: string | null;
  weight_history: { start: string; end: string; days: number; gain_kg: string; adg_kg: string | null }[];
}

export interface PaymentMethod {
  provider: string; // value for /public/{org}/orders/{id}/pay/{provider}
  label: string;
  input: string; // what the customer must supply, e.g. "phone"
}

export interface AuditLogEntry {
  id: string;
  user_id: string | null;
  user_name: string | null; // null for system actions and platform-support staff
  action: string;
  entity_type: string;
  entity_id: string | null;
  previous_value: Record<string, unknown> | null;
  new_value: Record<string, unknown> | null;
  created_at: string;
}

// ---- Crop sales (made outside the web shop), costs and per-planting economics ----
export interface CropSaleRow {
  id: string; planting_id: string; sale_date: string; quantity: string; unit: string; unit_price: string; amount: string;
  customer_id: string | null; buyer_name: string | null; notes: string | null; source: string;
  voided_at: string | null; void_reason: string | null; created_at: string; in_finance: boolean;
}
export interface CropCostRow {
  id: string; planting_id: string; cost_date: string; category: string; amount: string; description: string | null;
  source: string; voided_at: string | null; void_reason: string | null; created_at: string; in_finance: boolean;
}
export interface PlantingEconomics {
  planting_id: string; planting_number: string; crop_type: string; variety: string | null; status: string; is_closed: boolean;
  unit: string | null; acquisition_cost: string; input_cost: string; labour_cost: string; other_cost: string; total_investment: string;
  revenue_web: string; revenue_direct: string; total_revenue: string; profit: string;
  quantity_harvested: string; quantity_sold_web: string; quantity_sold_direct: string; stock_on_hand: string;
  listed_price: string | null; stock_value: string | null; avg_price_per_unit: string | null; cost_per_unit: string | null;
}
export interface CropEconomicsTotals {
  plantings: number; total_investment: string; revenue_web: string; revenue_direct: string; total_revenue: string;
  profit: string; closed_plantings: number; closed_profit: string;
}
export interface CropEconomicsReport { plantings: PlantingEconomics[]; totals: CropEconomicsTotals }
export interface PlantingBreakdown {
  summary: PlantingEconomics; costs: CropCostRow[]; direct_sales: CropSaleRow[];
  web_sales: { order_id: string; date: string; quantity: string; unit_price: string; amount: string; status: string }[];
}
export interface CropSaleResult { sale: CropSaleRow; ledger: string; stock_warning: string | null }

// --- Role management (owner-controlled access) ---
export interface RoleDetail {
  id: string;
  name: string;
  description: string | null;
  is_system: boolean;
  locked: boolean;
  permissions: string[];
  default_permissions: string[] | null;
  differs_from_default: boolean;
  user_count: number;
}

export interface RolePermissionInfo {
  code: string;
  description: string;
  group: string;
  group_label: string;
}

export interface RoleCatalog {
  permissions: RolePermissionInfo[];
  can_grant: string[];
}