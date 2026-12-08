"""A payslip as a PDF. reportlab is imported inside the function (as finance/pdf.py does) so merely importing this module is cheap."""
import io
import calendar

from app.modules.payroll.models import Payslip, PayslipAdjustment, PayrollRun


def render_payslip_pdf(payslip: Payslip, lines: list[PayslipAdjustment], run: PayrollRun, organization_name: str, employee) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    money = lambda v: f"{float(v):,.2f}"
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, topMargin=18 * mm, bottomMargin=18 * mm, leftMargin=18 * mm, rightMargin=18 * mm,
                            title=f"Payslip {payslip.employee_number} {calendar.month_name[run.period_month]} {run.period_year}")
    styles = getSampleStyleSheet()
    title = ParagraphStyle("PayslipTitle", parent=styles["Title"], fontSize=18, spaceAfter=1 * mm)
    small = ParagraphStyle("PayslipSmall", parent=styles["Normal"], fontSize=8, textColor=colors.grey)
    grid = [("FONTSIZE", (0, 0), (-1, -1), 9), ("ALIGN", (1, 0), (-1, -1), "RIGHT"), ("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.grey),
            ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold")]

    earnings = [["Earnings", "KES"], [f"Basic pay ({payslip.pay_frequency}" + (f", {payslip.days_paid:g} days" if payslip.days_paid is not None else "") + ")", money(payslip.basic_earned)]]
    earnings += [[l.label, money(l.amount)] for l in lines if l.kind == "earning"]
    earnings.append(["Gross pay", money(payslip.gross_pay)])
    deductions = [["Deductions", "KES"], ["PAYE", money(payslip.paye)], ["NSSF", money(payslip.nssf_employee)], ["SHIF", money(payslip.shif)],
                  ["Affordable housing levy", money(payslip.housing_levy_employee)]]
    deductions += [[l.label, money(l.amount)] for l in lines if l.kind == "deduction"]
    deductions.append(["Total deductions", money(payslip.total_deductions)])
    extra = [[l.label + " (reimbursement)", money(l.amount)] for l in lines if l.kind == "reimbursement"]

    story = [
        Paragraph(organization_name, title),
        Paragraph(f"Payslip for {calendar.month_name[run.period_month]} {run.period_year}", styles["Heading3"]),
        Spacer(1, 3 * mm),
        Table([["Employee", payslip.employee_name, "Employee no", payslip.employee_number],
               ["Job title", payslip.job_title or "-", "KRA PIN", employee.tax_pin or "-"],
               ["National ID", employee.national_id_number or "-", "NSSF no", employee.social_security_number or "-"]],
              colWidths=[28 * mm, 58 * mm, 28 * mm, 58 * mm], style=TableStyle([("FONTSIZE", (0, 0), (-1, -1), 9), ("TEXTCOLOR", (0, 0), (0, -1), colors.grey), ("TEXTCOLOR", (2, 0), (2, -1), colors.grey)])),
        Spacer(1, 5 * mm),
        Table(earnings, colWidths=[130 * mm, 42 * mm], style=TableStyle(grid + [("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold")])),
        Spacer(1, 4 * mm),
        Table(deductions, colWidths=[130 * mm, 42 * mm], style=TableStyle(grid + [("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold")])),
    ]
    if extra:
        story += [Spacer(1, 4 * mm), Table([["Added to take-home (not taxed)", "KES"]] + extra, colWidths=[130 * mm, 42 * mm], style=TableStyle(grid))]
    story += [Spacer(1, 5 * mm),
              Table([["NET PAY", money(payslip.net_pay)]], colWidths=[130 * mm, 42 * mm],
                    style=TableStyle([("FONTSIZE", (0, 0), (-1, -1), 12), ("FONTNAME", (0, 0), (-1, -1), "Helvetica-Bold"), ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                                      ("BACKGROUND", (0, 0), (-1, -1), colors.whitesmoke), ("BOX", (0, 0), (-1, -1), 0.5, colors.grey)])),
              Spacer(1, 3 * mm),
              Paragraph(f"Taxable pay {money(payslip.taxable_pay)}. Paid by {payslip.payment_method or 'not specified'}"
                        + (f" to {payslip.payment_destination}" if payslip.payment_destination else "") + ".", small),
              Paragraph(f"Employer contributions (not deducted from pay): NSSF {money(payslip.nssf_employer)}, housing levy {money(payslip.housing_levy_employer)}, NITA {money(payslip.nita_levy)}.", small)]
    doc.build(story)
    return buffer.getvalue()
