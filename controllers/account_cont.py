from odoo.http import request
from odoo import http
import json
from datetime import date, datetime
from odoo.tools import DEFAULT_SERVER_DATE_FORMAT
from werkzeug.utils import redirect


class CustomJSONEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, date):
            return obj.strftime(DEFAULT_SERVER_DATE_FORMAT)
        return super().default(obj)


class AccountController(http.Controller):

    @http.route(['/manual_reconcile', '/entries'], auth='user')
    def dock(self, **kw):
        # Check if the user has the 'account.group_account_user' or 'account.group_account_invoice' group
        if request.env.user.has_group('account.group_account_user') or request.env.user.has_group(
                'account.group_account_invoice'):
            return request.render('quickbooks_manual_reconcile.reconcile_template')
        else:
            return redirect('/')

    @http.route('/reconcile/company', type='http', auth='user', csrf=False, cors='*')
    def get_company(self):
        companies = request.env['res.company'].search([])

        company_data = []

        if companies:
            for company in companies:
                company_data.append({
                    'id': company.id,
                    'name': company.name,
                    'currency': company.currency_id.symbol
                })
            result = {
                'status': 'success',
                'data': company_data
            }
            return json.dumps(result)
        else:
            return json.dumps({
                'status': 'no company found',
            })

    @http.route('/reconcile/reconciled_data', type='http', auth='user', csrf=False, cors='*')
    def get_reconciled_date(self):
        data = request.env['manual.reconcile.report'].search([])

        reconcile_data = []

        if data:
            for entry in data:
                reconcile_data.append({
                    'report_id': entry.id,
                    'company_id': entry.company_id.name,
                    'currency': entry.company_id.currency_id.symbol,
                    'account_id': entry.account_id.name,
                    'ending_date': entry.ending_date,
                    'ending_balance': entry.ending_balance,
                    'starting_balance': entry.starting_balance,
                    'difference': entry.difference,
                    'state': entry.state,
                    'account_move_line_ids': entry.account_move_line_ids.ids,
                })
            result = {
                'status': 'success',
                'data': reconcile_data
            }
            return json.dumps(result, cls=CustomJSONEncoder)
        else:
            return json.dumps({
                'status': 'no data found',
            })

    @http.route('/reconcile/reconciled_data/<int:object_id>', type='http', auth='user', csrf=False, cors='*')
    def resume_reconciled_date(self, object_id):
        data = request.env['manual.reconcile.report'].search([('id', '=', object_id)])

        reconcile_data = []

        if data:
            for entry in data:
                reconcile_data.append({
                    'report_id': entry.id,
                    'company_id': entry.company_id.id,
                    'currency': entry.company_id.currency_id.symbol,
                    'account_id': entry.account_id.id,
                    'ending_date': entry.ending_date,
                    'ending_balance': entry.ending_balance,
                    'difference': entry.difference,
                    'starting_balance': entry.starting_balance,
                    'state': entry.state,
                    'account_move_line_ids': entry.account_move_line_ids.ids,
                })
            result = {
                'status': 'success',
                'data': reconcile_data
            }
            return json.dumps(result, cls=CustomJSONEncoder)
        else:
            return json.dumps({
                'status': 'no data found',
            })

    @http.route('/reconcile/accounts/<int:company_id>', type='http', auth='user', csrf=False, cors='*')
    def get_accounts(self, company_id):
        accounts = request.env['account.account'].with_company(company_id).search([('company_ids', 'in', [company_id])])
        account_data = []

        if accounts:
            for account in accounts:
                account_data.append({
                    'id': account.id,
                    'name': f"{account.code or ''} {account.name or ''}".strip(),
                    'beginning_balance': account.beginning_balance,
                    'last_statement_ending_date': account.last_statement_ending_date,
                })
            result = {
                'status': 'success',
                'data': account_data
            }
            return json.dumps(result)
        else:
            return json.dumps({
                'status': 'no account found',
            })

    @http.route('/reconcile/invoices/<int:company_id>/<int:account_id>', type='http', auth='user', csrf=False,
                cors='*')
    def get_invoices_for_account(self, company_id, account_id, **kwargs):
        date_str = kwargs['date']

        Account = request.env['account.account'].with_company(company_id)
        accounts = Account.browse(account_id)
        account_name = f"{accounts.code or ''} {accounts.name or ''}".strip() if accounts.exists() else ""

        date_obj = datetime.strptime(date_str, '%Y-%m-%d')
        formatted_date = date_obj.strftime('%Y-%m-%d')

        payment_fields = request.env['account.payment']._fields
        if 'cheque_number' in payment_fields:
            cheque_select = "COALESCE(MAX(ap.cheque_number), '') AS cheque_number,"
            payment_join = "LEFT JOIN account_payment AS ap ON (ap.id = am.origin_payment_id OR ap.move_id = am.id)"
        elif 'check_number' in payment_fields:
            cheque_select = "COALESCE(MAX(ap.check_number), '') AS cheque_number,"
            payment_join = "LEFT JOIN account_payment AS ap ON (ap.id = am.origin_payment_id OR ap.move_id = am.id)"
        else:
            cheque_select = "'' AS cheque_number,"
            payment_join = ""

        query = f"""
        SELECT
            aml.id AS invoice_id,
            am.state AS status,
            aml.ref AS ref,
            {cheque_select}
            aml.account_id AS account_id,
            aml.manual_reconciled AS manual_reconcile,
            am.date AS invoice_date,
            am.company_id AS company_id,
            rc.name AS company_name,
            res_partner.name AS partner_name,
            SUM(aml.credit) AS credit,
            SUM(aml.debit) AS debit,
            aj.name AS invoice_type
        FROM
            account_move AS am
        JOIN
            account_move_line AS aml ON am.id = aml.move_id
        JOIN
            account_account AS aa ON aml.account_id = aa.id
        LEFT JOIN
            res_partner ON am.partner_id = res_partner.id
        {payment_join}
        JOIN
            account_journal AS aj ON am.journal_id = aj.id
        JOIN
            res_company AS rc ON am.company_id = rc.id
        WHERE
            am.state = 'posted'
            AND aa.id = %s
            AND am.date IS NOT NULL
            AND aml.manual_reconciled = 'not_match'
            AND am.company_id = %s
            AND am.date <= %s
        GROUP BY
            aml.id, am.company_id, aml.ref, aml.manual_reconciled, aml.account_id, am.date, rc.name, res_partner.name, aj.name, am.state;
        """
        request.env.cr.execute(query, (account_id, company_id, formatted_date))
        invoice_data = request.env.cr.dictfetchall()

        for entry in invoice_data:
            if isinstance(entry['invoice_type'], dict):
                entry['invoice_type'] = list(entry['invoice_type'].values())[0]

            entry['account_name'] = account_name

            if not entry.get('cheque_number'):
                entry['cheque_number'] = ''

        result = {
            'status': 'success',
            'data': invoice_data
        }

        return json.dumps(result, cls=CustomJSONEncoder)

    @http.route('/reconcile/invoices/save/<int:company_id>', type='jsonrpc', auth='user', csrf=False, cors='*',
                methods=['POST', 'GET', 'OPTIONS'])
    def get_reconciled_data(self, company_id, **kwargs):
        try:
            raw_data = request.httprequest.data
            json_data = json.loads(raw_data) if raw_data else {}
            if json_data and 'params' in json_data and isinstance(json_data['params'], dict):
                json_data = json_data['params']

            if json_data:
                account_id = json_data.get('account_id')
                try:
                    account_id = int(account_id) if account_id else False
                except (ValueError, TypeError):
                    account_id = False

                item_ids = json_data.get('reconciled_entries') or []
                ending_date = str(json_data.get('ending_date') or '')
                bal = self._clean_float(json_data.get('ending_balance'))
                startbal = self._clean_float(json_data.get('starting_balance'))
                diffbal = self._clean_float(json_data.get('difference'))
                state = json_data.get('state') or 'pending'

                raw_report_id = json_data.get('report_id')
                try:
                    report_id = int(raw_report_id) if raw_report_id else 0
                except (ValueError, TypeError):
                    report_id = 0

                if account_id:
                    account = request.env['account.account'].sudo().with_company(company_id).browse(account_id)
                    if account.exists():
                        account.write({
                            'beginning_balance': bal,
                            'last_statement_ending_date': ending_date,
                        })

                int_array = []
                for item in item_ids:
                    try:
                        int_array.append(int(item))
                    except (ValueError, TypeError):
                        pass

                if state == 'completed' and int_array:
                    lines = request.env['account.move.line'].sudo().browse(int_array)
                    if lines.exists():
                        lines.write({'manual_reconciled': 'match'})

                values = {
                    'company_id': company_id,
                    'account_id': account_id,
                    'ending_date': ending_date,
                    'starting_balance': startbal,
                    'difference': diffbal,
                    'state': state,
                    'ending_balance': bal,
                    'account_move_line_ids': [(6, 0, int_array)],
                }

                report = request.env['manual.reconcile.report'].browse(report_id) if report_id > 0 else False
                if report and report.exists():
                    report.write(values)
                else:
                    request.env['manual.reconcile.report'].create(values)

            return {
                'status': 'Success'
            }
        except Exception as e:
            return {'status': 'Failed', 'message': f'Error: Invalid data!!! {str(e)}'}

    @staticmethod
    def _clean_float(val):
        if val is None or val == '':
            return 0.0
        if isinstance(val, (int, float)):
            return float(val)
        cleaned = str(val).strip().replace(',', '')
        try:
            return float(cleaned)
        except (ValueError, TypeError):
            return 0.0
