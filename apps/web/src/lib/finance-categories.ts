// Ledger categories, grouped for the Record transaction form. The API (and the database) accept every one of these for
// either type, so grouping only decides what is offered first. Keep in step with CATEGORY_PATTERN in the API's finance schemas.

export const INCOME_CATEGORIES = [
  "livestock_sale", "milk_sale", "crop_sale", "fodder_sale", "poultry_sale", "egg_sale", "fish_sale", "rabbit_sale",
  "manure_sale", "hides_skins_sale", "breeding_service", "training_revenue", "asset_sale",
  "grants_subsidies", "rental_income", "interest_income", "other_revenue",
] as const;

export const EXPENSE_CATEGORIES = [
  "livestock_acquisition", "feed", "veterinary", "breeding_costs", "labour", "transport", "utilities", "maintenance", "equipment",
  "seed", "fertilizer", "chemicals", "fuel", "lease", "insurance", "marketing", "packaging", "communication", "professional_fees",
  "taxes_licenses", "bank_charges", "mobile_money_charges", "interest_expense", "payment_processing_fee", "other_expense",
] as const;

export const categoryLabel = (c: string) => c.replace(/_/g, " ");
export const categoriesFor = (type: "income" | "expense"): readonly string[] =>
  type === "income" ? INCOME_CATEGORIES : EXPENSE_CATEGORIES;
