"""Real six independent Spring Boot JVM + existing local MySQL acceptance.

Preserves all schemas and test records, uses random business IDs, and stops only
its own JVMs. A loopback transparent proxy forwards real Payment HTTP responses;
a bounded in-memory gate delays responses to exercise an actual Order timeout.
It has no fault-control HTTP API. Logs/evidence are redacted under .local/phase1c-*.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import importlib.util
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('four_service_acceptance', ROOT / 'scripts/smoke-four-services.py')
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
SERVICES = ('user', 'product', 'inventory', 'cart', 'order', 'payment')
TABLES = base.TABLES | {'order': 'orders', 'payment': 'payments'}
base.SERVICES = SERVICES
base.TABLES = TABLES
require = base.require


def utc():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


def is_request_trace(line, trace_id):
    if line.startswith('{'):
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            return False
        return event.get('message') == 'http_request' and event.get('traceId') == trace_id
    return 'traceId=' + trace_id + ' ' in line and ' method=' in line


class PaymentProxy:
    """Transparent forwarding only; the test runner controls a bounded delay gate."""
    def __init__(self, port, backend_port):
        self.backend_port = backend_port
        self.delay_until = 0
        self.events = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                self.forward()

            def do_POST(self):
                self.forward()

            def forward(self):
                delayed = time.monotonic() < owner.delay_until
                data = self.rfile.read(int(self.headers.get('Content-Length', '0'))) if self.command == 'POST' else None
                request = urllib.request.Request(f'http://127.0.0.1:{owner.backend_port}{self.path}', data=data,
                                                 method=self.command, headers={k: v for k, v in self.headers.items() if k.lower() not in ('host', 'connection')})
                try:
                    response = urllib.request.urlopen(request, timeout=4)
                except urllib.error.HTTPError as failure:
                    response = failure
                except OSError:
                    self.send_error(502)
                    return
                with response:
                    payload = response.read()
                    try:
                        payment_status = json.loads(payload).get('status')
                    except (ValueError, AttributeError):
                        payment_status = None
                    owner.events.append({'timeUtc': utc(), 'method': self.command, 'path': self.path,
                                         'backendHttpStatus': response.status, 'backendPaymentStatus': payment_status,
                                         'delayedResponse': delayed, 'requestId': response.headers.get('X-Request-Id'),
                                         'sentRequestId': self.headers.get('X-Request-Id')})
                    # The backend already completed the real HTTP operation. Delaying the
                    # complete response makes Order unable to observe its actual result.
                    if delayed:
                        time.sleep(5)
                    try:
                        self.send_response(response.status)
                        self.send_header('Content-Type', 'application/json')
                        if response.headers.get('X-Request-Id'):
                            self.send_header('X-Request-Id', response.headers['X-Request-Id'])
                        self.send_header('Content-Length', str(len(payload)))
                        self.end_headers()
                        self.wfile.write(payload)
                    except (ConnectionError, OSError):
                        pass

        self.server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.delay_until = 0
        self.server.shutdown()
        self.server.server_close()


class Acceptance(base.Acceptance):
    def __init__(self, args):
        super().__init__(args)
        destination = self.run.with_name(self.run.name.replace('phase1b-', 'phase1c-'))
        self.run.rename(destination)
        self.run = destination
        self.http = []
        self.experiments = []
        self.proxy = None
        self.trace_id = uuid.uuid4().hex
        self.started_utc = utc()
        self.proxy_port = base.free_ports(1)[0]

    def call(self, service, method, path, body=None, token=None, internal=None,
             idem=None, expected=200, code=None, with_status=False,
             content_type='application/json', accept=None):
        request_id = 'phase1c-' + uuid.uuid4().hex
        headers = {'Content-Type': content_type, 'X-Request-Id': request_id}
        if self.trace_id:
            headers['traceparent'] = '00-' + self.trace_id + '-' + secrets.token_hex(8) + '-01'
        if accept:
            headers['Accept'] = accept
        if token:
            headers['Authorization'] = 'Bearer ' + token
        if internal:
            headers['X-Service-Token'] = internal
        if idem:
            headers['Idempotency-Key'] = idem
        request = urllib.request.Request(f'http://127.0.0.1:{self.ports[service]}{path}', method=method,
                                         data=None if body is None else json.dumps(body).encode(), headers=headers)
        try:
            response = urllib.request.urlopen(request, timeout=15)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            status = response.status
            result = json.loads(response.read())
            statuses = (expected,) if isinstance(expected, int) else expected
            self.http.append({'timeUtc': utc(), 'service': service, 'method': method, 'path': path,
                              'httpStatus': status, 'requestId': response.headers.get('X-Request-Id'),
                              'sentRequestId': request_id, 'traceId': self.trace_id,
                              'code': result.get('code'), 'businessStatus': result.get('status')})
            require(status in statuses, f'{service} {method} {path}: expected {statuses}, got {status}, code={result.get("code")}')
            require(response.headers.get('X-Request-Id'), service + ': missing request correlation')
            if service == 'order' and status == 202:
                require(re.fullmatch(r'/api/orders/[0-9a-f-]{36}', response.headers.get('Location', ''))
                        and response.headers.get('Retry-After') == '2', 'Accepted Order response requires Location and Retry-After: 2')
            if status >= 400:
                require(result.get('requestId') and 'traceId' in result and isinstance(result.get('retryable'), bool), service + ': incomplete error envelope')
            if code:
                require(result.get('code') == code, f'{service}: expected {code}, got {result.get("code")}')
            if status == 405:
                require(response.headers.get('Allow'), 'Method rejection must retain the Allow header')
            return (status, result) if with_status else result

    def preflight(self):
        # Reuse the previous schema/client/JDK checks and per-service credential filtering.
        super().preflight()
        for service in ('order', 'payment'):
            self.environments[service]['SPRING_PROFILES_ACTIVE'] = 'local'
        self.environments['payment'].update({'PAYMENT_SIMULATION_OUTCOME': 'SUCCESS', 'PAYMENT_SIMULATION_DELAY_SECONDS': '0'})
        self.environments['order'].update({name.upper() + '_BASE_URL': f'http://127.0.0.1:{self.ports[name]}' for name in ('user', 'product', 'inventory', 'cart')})
        self.environments['order'].update({'PAYMENT_BASE_URL': f'http://127.0.0.1:{self.proxy_port}', 'ORDER_FAIL_AFTER_RESERVE_ONCE': 'false'})
        self.proxy = PaymentProxy(self.proxy_port, self.ports['payment'])

    def restart(self, service, label, **environment):
        self.stop(service)
        self.environments[service].update(environment)
        self.start(service, label)
        self.ready(service)

    def until_order(self, order_id, token, statuses, timeout=45):
        deadline = time.monotonic() + timeout
        last = None
        while time.monotonic() < deadline:
            last = self.call('order', 'GET', '/api/orders/' + order_id, token=token)
            if last['status'] in statuses:
                return last
            time.sleep(.15)
        raise AssertionError('Order did not reach ' + ','.join(statuses) + '; last=' + str(last and last['status']))

    def user(self):
        username = 'phase1c_' + uuid.uuid4().hex[:20]
        password = secrets.token_urlsafe(24)
        self.redactions.add(password)
        identity = self.call('user', 'POST', '/api/users/register', {'username': username, 'password': password}, expected=201)
        self.recent_timestamp(identity['createdAt'], 'User.createdAt')
        return identity['id'], self.login(username, password)

    def recent_timestamp(self, value, label):
        require(isinstance(value, str) and value.endswith('Z'), label + ': expected a UTC timestamp')
        observed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        started = datetime.fromisoformat(self.started_utc)
        require(started - timedelta(seconds=5) <= observed <= datetime.now(timezone.utc) + timedelta(seconds=5),
                label + ': timestamp outside this validation run UTC window')

    def product(self, admin, quantity, price='39.90'):
        item = self.call('product', 'POST', '/api/admin/products', {'name': 'phase1c-' + uuid.uuid4().hex[:12],
                         'description': 'Retained real six-JVM local acceptance', 'unitPrice': price, 'currency': 'CNY', 'status': 'ON_SALE'},
                         token=admin, idem='product:' + str(uuid.uuid4()), expected=201)
        self.recent_timestamp(item['createdAt'], 'Product.createdAt')
        self.recent_timestamp(item['updatedAt'], 'Product.updatedAt')
        stock = self.call('inventory', 'PUT', f'/api/admin/inventory/{item["id"]}/stock', {'initialQty': quantity}, token=admin,
                          idem='initial:' + str(uuid.uuid4()), expected=201)
        self.recent_timestamp(stock['updatedAt'], 'Inventory.updatedAt')
        return item

    def cart_add(self, token, item, quantity=1):
        cart = self.call('cart', 'GET', '/api/cart', token=token)
        updated = self.call('cart', 'POST', '/api/cart/items', {'productId': item['id'], 'quantity': quantity, 'expectedVersion': cart['version']},
                            token=token, idem='cart:' + str(uuid.uuid4()))
        self.recent_timestamp(updated['updatedAt'], 'Cart.updatedAt')
        return updated

    def create(self, token, cart, key=None, expected=(200, 201, 202, 409)):
        return self.call('order', 'POST', '/api/orders', {'cartVersion': cart['version']}, token=token,
                         idem=key or 'order:' + str(uuid.uuid4()), expected=expected, with_status=True)

    def fresh_order(self, admin, quantity=5, price='39.90'):
        uid, token = self.user()
        item = self.product(admin, quantity, price)
        cart = self.cart_add(token, item)
        status, order = self.create(token, cart)
        require(status != 409, 'Fresh stocked order must not fail')
        order = self.until_order(order['id'], token, {'PENDING_PAYMENT'})
        return uid, token, item, cart, order

    def reservation(self, order_id):
        return self.call('inventory', 'GET', '/internal/inventory/reservations/by-order/' + order_id, internal=self.config['ORDER_SERVICE_TOKEN'])

    def payment(self, order_id):
        return self.call('payment', 'GET', '/internal/payments/by-order/' + order_id, internal=self.config['ORDER_SERVICE_TOKEN'])

    def pay(self, token, order, key=None):
        return self.call('order', 'POST', '/api/orders/' + order['id'] + '/pay', {}, token=token,
                         idem=key or 'pay:' + str(uuid.uuid4()), expected=(200, 202))

    def experiment(self, name, target, severity, **details):
        start = utc()
        baseline_end = self.experiments[0]['abnormalStartUtc'] if self.experiments else start
        event = {'experimentId': 'phase1c-' + name + '-' + secrets.token_hex(4), 'targetService': target,
                 'severity': severity, 'abnormalStartUtc': start, 'normalStartUtc': self.started_utc,
                 'normalEndUtc': baseline_end, 'normalWindow': 'Shared observed baseline before the first explicit fault; no detector evaluation', **details}
        self.experiments.append(event)
        return event

    def end_experiment(self, event, recovery):
        event.update({'abnormalEndUtc': utc(), 'recovery': recovery, 'recoveredUtc': utc()})

    def run_checks(self):
        self.preflight()
        for service in SERVICES:
            self.start(service, 'first')
        for service in SERVICES:
            self.ready(service)
        self.initial_pids = {s: p.pid for s, p in self.processes.items()}
        require(len(set(self.initial_pids.values())) == 6, 'Expected six independent JVMs')
        self.record('Six independent Spring Boot JVMs healthy against six existing local MySQL schemas', ports=self.ports, pids=self.initial_pids)
        for service in SERVICES:
            require(self.sql(service, 'SELECT version FROM flyway_schema_history WHERE success=1 AND version IS NOT NULL ORDER BY installed_rank;').splitlines() == ['1', '2'], service + ': Flyway V1/V2')
            self.sql(service, 'SELECT COUNT(*) FROM ' + TABLES[service] + ';')
            for other in SERVICES:
                if service != other:
                    for role in ('app', 'migrate'):
                        self.sql(service, f'SELECT 1 FROM ms_{other}.{TABLES[other]} LIMIT 0;', role=role, denied=True)
        self.record('Six successful Flyway V1/V2 histories and all runtime/migration cross-schema reads rejected')
        admin = self.login(self.config['ADMIN_USERNAME'], self.config['ADMIN_PASSWORD'])
        order_credential = self.config['ORDER_SERVICE_TOKEN']
        self.current = 'Order auth and Payment internal authorization'
        self.call('order', 'GET', '/api/orders', expected=401)
        self.call('payment', 'GET', '/internal/payments/by-order/' + str(uuid.uuid4()), expected=401)
        self.call('payment', 'GET', '/internal/payments/by-order/' + str(uuid.uuid4()), internal=self.config['CART_SERVICE_TOKEN'], expected=(401, 403))
        self.record('Order user authentication and Payment internal caller restrictions')

        self.current = 'HTTP protocol input errors preserve client status and JSON envelope'
        self.call('user', 'POST', '/api/users/register', {}, content_type='text/plain', expected=415, code='VALIDATION_ERROR')
        self.call('product', 'DELETE', '/api/admin/products/' + str(uuid.uuid4()), token=admin, expected=405, code='VALIDATION_ERROR')
        self.call('product', 'GET', '/api/products', accept='text/plain', expected=406, code='VALIDATION_ERROR')
        self.record('Unsupported content type, method and Accept return 415/405/406 JSON errors; 405 retains Allow')

        self.current = 'full real HTTP chain and immutable snapshot'
        uid, token, item, cart, order = self.fresh_order(admin)
        public_item = self.call('product', 'GET', '/api/products/' + item['id'])
        require(public_item['id'] == item['id'], 'Product browse missing')
        reservation = self.reservation(order['id'])
        require(reservation['status'] == 'RESERVED', 'Creation must reserve real Inventory')
        require(order['expiresAt'] == reservation['expiresAt'], 'Order and Inventory persisted reservation expiry differ')
        self.record('Business timestamps remain in the actual UTC run window and reservation expiry matches Order',
                    jvmTimezone=self.jvm_timezone, orderId=order['id'], expiresAt=order['expiresAt'])
        require(order['items'][0]['productId'] == item['id'] and Decimal(str(order['totalAmount'])) == Decimal('39.90'), 'Order snapshot/authoritative amount mismatch')
        edit = self.call('product', 'PATCH', '/api/admin/products/' + item['id'], {'name': item['name'], 'description': item['description'],
                         'unitPrice': '80.00', 'status': 'ON_SALE', 'expectedVersion': item['version']},
                         token=admin, idem='edit:' + str(uuid.uuid4()))
        self.recent_timestamp(edit['createdAt'], 'Updated Product.createdAt')
        self.recent_timestamp(edit['updatedAt'], 'Updated Product.updatedAt')
        edited_cart = self.cart_add(token, item, 1)
        self.call('product', 'PATCH', '/api/admin/products/' + item['id'], {'status': 'OFF_SALE', 'expectedVersion': edit['version']},
                  token=admin, idem='offsale:' + str(uuid.uuid4()))
        self.pay(token, order)
        paid = self.until_order(order['id'], token, {'PAID'})
        require(Decimal(str(paid['totalAmount'])) == Decimal('39.90') and paid['items'] == order['items'], 'Product/Cart changes mutated order snapshot')
        payment = self.payment(order['id'])
        require(payment['status'] == 'SUCCESS' and Decimal(str(payment['amount'])) == Decimal('39.90'), 'Payment must use frozen Order amount')
        require(self.reservation(order['id'])['status'] == 'CONFIRMED' and self.stock(item['id'])[:3] == (4, 0, 1), 'Successful payment must confirm once')
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            after_cart = self.call('cart', 'GET', '/api/cart', token=token)
            cleanup_count = self.sql('cart', "SELECT COUNT(*) FROM checkout_cleanups WHERE order_id='" + order['id'] + "';")
            if cleanup_count == '1':
                break
            time.sleep(.15)
        require(after_cart['items'][0]['quantity'] == 2 and cleanup_count == '1', 'Paid cleanup deleted edited post-snapshot Cart')
        self.call('payment', 'POST', '/internal/payments', {'orderId': order['id'], 'amount': '0.01', 'currency': 'CNY'}, internal=order_credential,
                  idem='tamper:' + str(uuid.uuid4()), expected=409)
        self.call('order', 'POST', '/api/orders/' + order['id'] + '/pay', {'amount': '0.01'}, token=token, idem='body:' + str(uuid.uuid4()), expected=400)
        require(self.payment(order['id']) == payment, 'Tampered replay changed Payment')
        stranger, stranger_token = self.user()
        self.call('order', 'GET', '/api/orders/' + order['id'], token=stranger_token, expected=404)
        self.record('Register/login Product Cart Order reserve Payment confirm/query use real HTTP; frozen price/items survive Product and Cart changes',
                    orderId=order['id'], paymentId=payment['id'], productId=item['id'], cartCleanupPreservedEditedItem=True)

        self.current = 'idempotent creation and concurrent pay'
        uid2, token2 = self.user()
        item2 = self.product(admin, 10)
        cart2 = self.cart_add(token2, item2, 2)
        create_key = 'same-create:' + str(uuid.uuid4())
        with ThreadPoolExecutor(max_workers=3) as executor:
            created = list(executor.map(lambda _: self.create(token2, cart2, create_key), range(3)))
        ids = {body['id'] for status, body in created if status != 409}
        require(len(ids) == 1 and len(created) == 3, 'Concurrent same create key produced multiple orders')
        idempotent = self.until_order(next(iter(ids)), token2, {'PENDING_PAYMENT'})
        with ThreadPoolExecutor(max_workers=3) as executor:
            repeated_pay = list(executor.map(lambda _: self.pay(token2, idempotent), range(3)))
        paid2 = self.until_order(idempotent['id'], token2, {'PAID'})
        self.pay(token2, paid2)
        require(self.sql('payment', "SELECT COUNT(*) FROM payments WHERE order_id='" + paid2['id'] + "';") == '1', 'Duplicate payment record')
        require(self.stock(item2['id'])[:3] == (8, 0, 2), 'Duplicate pay changed Inventory twice')
        self.record('Concurrent same-key creates reuse one Order; same/different pay keys reuse one persistent Payment and one stock confirmation', orderId=paid2['id'])

        self.current = 'concurrent stock shortage across orders'
        race_item = self.product(admin, 1)
        race_users = [self.user() for _ in range(2)]
        race_carts = [self.cart_add(t, race_item) for _, t in race_users]
        with ThreadPoolExecutor(max_workers=2) as executor:
            race_results = list(executor.map(lambda n: self.create(race_users[n][1], race_carts[n]), range(2)))
        race_ids = []
        for status, body in race_results:
            race_ids.append(body['id'] if status != 409 else body['details']['orderId'])
        race_orders = [self.until_order(oid, race_users[n][1], {'PENDING_PAYMENT', 'CREATE_FAILED'}) for n, oid in enumerate(race_ids)]
        require(sorted(o['status'] for o in race_orders) == ['CREATE_FAILED', 'PENDING_PAYMENT'], 'Expected one stock race winner')
        require(self.stock(race_item['id'])[:3] == (0, 1, 0), 'Concurrent creation oversold Inventory')
        winner_index = next(n for n, o in enumerate(race_orders) if o['status'] == 'PENDING_PAYMENT')
        self.call('order', 'POST', '/api/orders/' + race_orders[winner_index]['id'] + '/cancel', {}, token=race_users[winner_index][1],
                  idem='cancel:' + str(uuid.uuid4()), expected=(200, 202))
        cancelled = self.until_order(race_orders[winner_index]['id'], race_users[winner_index][1], {'CANCELLED'})
        require(self.stock(race_item['id'])[:3] == (1, 0, 0), 'Cancel did not release Inventory')
        self.call('payment', 'POST', '/internal/payments', {'orderId': cancelled['id'], 'amount': cancelled['totalAmount'], 'currency': 'CNY'},
                  internal=order_credential, idem='late:' + str(uuid.uuid4()), expected=409, code='PAYMENT_CLOSED')
        self.record('Concurrent orders cannot oversell; insufficient stock compensates; cancel closes payment before release and late payment is fenced', orderIds=race_ids)

        self.current = 'stale Cart version and authoritative Product creation validation'
        _, stale_token = self.user()
        stale_item = self.product(admin, 6)
        stale_cart = self.cart_add(stale_token, stale_item)
        self.cart_add(stale_token, stale_item)
        before_stale = self.stock(stale_item['id'])
        stale_status, stale_result = self.create(stale_token, stale_cart)
        stale_id = stale_result['id'] if stale_status != 409 else stale_result['details']['orderId']
        stale_order = self.until_order(stale_id, stale_token, {'CREATE_FAILED'})
        require(stale_order['failureCode'] == 'CART_VERSION_MISMATCH' and self.stock(stale_item['id']) == before_stale,
                'Stale Cart version creation must fail without consuming Inventory')
        _, authority_token = self.user()
        authority_item = self.product(admin, 6)
        authority_cart = self.cart_add(authority_token, authority_item, 2)
        changed = self.call('product', 'PATCH', '/api/admin/products/' + authority_item['id'],
                            {'unitPrice': '45.67', 'expectedVersion': authority_item['version']}, token=admin, idem='price:' + str(uuid.uuid4()))
        authority_status, authority_result = self.create(authority_token, authority_cart)
        require(authority_status != 409, 'Authoritative changed-price order should succeed')
        authority_order = self.until_order(authority_result['id'], authority_token, {'PENDING_PAYMENT'})
        require(Decimal(str(authority_order['totalAmount'])) == Decimal('91.34') and authority_order['items'][0]['productVersion'] == changed['version'],
                'Order did not query authoritative Product price/version after Cart insertion')
        self.call('order', 'POST', '/api/orders/' + authority_order['id'] + '/cancel', {}, token=authority_token,
                  idem='cancel-price:' + str(uuid.uuid4()), expected=(200, 202))
        self.until_order(authority_order['id'], authority_token, {'CANCELLED'})
        self.call('product', 'PATCH', '/api/admin/products/' + authority_item['id'], {'status': 'OFF_SALE', 'expectedVersion': changed['version']},
                  token=admin, idem='offsale-before:' + str(uuid.uuid4()))
        before_offsale = self.stock(authority_item['id'])
        off_status, off_result = self.create(authority_token, authority_cart)
        off_id = off_result['id'] if off_status != 409 else off_result['details']['orderId']
        off_order = self.until_order(off_id, authority_token, {'CREATE_FAILED'})
        require(off_order['failureCode'] == 'PRODUCT_NOT_PURCHASABLE' and self.stock(authority_item['id']) == before_offsale,
                'Order accepted Product taken off sale after Cart insertion')
        self.record('Stale Cart creates fail without stock; creation queries current authoritative Product price/version and rejects newly OFF_SALE products',
                    staleOrderId=stale_id, changedPriceOrderId=authority_order['id'], offSaleOrderId=off_id)

        self.current = 'multi-item Order insufficient stock atomic rollback'
        _, batch_token = self.user()
        enough = self.product(admin, 10)
        insufficient = self.product(admin, 1)
        self.cart_add(batch_token, enough, 2)
        batch_cart = self.cart_add(batch_token, insufficient, 2)
        before_batch = {p['id']: self.stock(p['id']) for p in (enough, insufficient)}
        batch_status, batch_result = self.create(batch_token, batch_cart)
        batch_id = batch_result['id'] if batch_status != 409 else batch_result['details']['orderId']
        batch_order = self.until_order(batch_id, batch_token, {'CREATE_FAILED'})
        require(batch_order['failureCode'] == 'INSUFFICIENT_STOCK' and {p['id']: self.stock(p['id']) for p in (enough, insufficient)} == before_batch,
                'Multi-item Order shortage partially reserved stock')
        self.record('Multi-item Order real Inventory reserve rolls back all stock when one line is insufficient', orderId=batch_id)

        self.current = 'concurrent pay and cancel terminal stock safety'
        _, pay_cancel_token, pay_cancel_item, _, pay_cancel_order = self.fresh_order(admin)
        def race_command(action):
            return self.call('order', 'POST', '/api/orders/' + pay_cancel_order['id'] + '/' + action, {}, token=pay_cancel_token,
                             idem=action + '-race:' + str(uuid.uuid4()), expected=(200, 202, 409), with_status=True)
        with ThreadPoolExecutor(max_workers=2) as executor:
            pay_cancel_results = list(executor.map(race_command, ('pay', 'cancel')))
        race_final = self.until_order(pay_cancel_order['id'], pay_cancel_token, {'PAID', 'CANCELLED'})
        race_payment = self.payment(race_final['id'])
        race_reservation = self.reservation(race_final['id'])
        if race_final['status'] == 'PAID':
            require(race_payment['status'] == 'SUCCESS' and race_reservation['status'] == 'CONFIRMED' and self.stock(pay_cancel_item['id'])[:3] == (4, 0, 1),
                    'Pay/cancel race produced paid-but-released or unconfirmed stock')
        else:
            require(race_payment['status'] == 'CLOSED' and race_reservation['status'] == 'RELEASED' and self.stock(pay_cancel_item['id'])[:3] == (5, 0, 0),
                    'Pay/cancel race cancellation lacks close/release fences')
        self.record('Concurrent pay/cancel settles only PAID+SUCCESS+CONFIRMED or CANCELLED+CLOSED+RELEASED',
                    orderId=race_final['id'], finalStatus=race_final['status'], commandHttpStatuses=[r[0] for r in pay_cancel_results])

        self.current = 'deterministic failed payment compensation'
        failed_event = self.experiment('failed-payment', 'payment', 'fixed FAILED outcome, only local profile')
        self.restart('payment', 'fixed-failed', PAYMENT_SIMULATION_OUTCOME='FAILED', PAYMENT_SIMULATION_DELAY_SECONDS='0')
        _, failed_token, failed_item, _, failed_order = self.fresh_order(admin)
        self.pay(failed_token, failed_order)
        failed_order = self.until_order(failed_order['id'], failed_token, {'PAYMENT_FAILED'})
        require(self.payment(failed_order['id'])['status'] == 'FAILED', 'Expected durable deterministic FAILED payment')
        require(self.stock(failed_item['id'])[:3] == (5, 0, 0), 'Failed payment stock not released')
        self.restart('payment', 'failed-recovery', PAYMENT_SIMULATION_OUTCOME='SUCCESS')
        require(self.payment(failed_order['id'])['status'] == 'FAILED', 'Restart/config change must not resample payment')
        self.end_experiment(failed_event, 'Restarted Payment with default SUCCESS; historical FAILED retained')
        self.record('Deterministic FAILED payment persists across configuration/restart; reservation releases exactly once', orderId=failed_order['id'])

        self.current = 'persistent PROCESSING and Payment restart'
        processing_event = self.experiment('processing-restart', 'payment', '10-second planned completion; restarted before resolveAt')
        self.restart('payment', 'processing', PAYMENT_SIMULATION_OUTCOME='SUCCESS', PAYMENT_SIMULATION_DELAY_SECONDS='10')
        _, processing_token, processing_item, _, processing_order = self.fresh_order(admin)
        processing = self.pay(processing_token, processing_order)
        require(processing['paymentStatus'] in ('PROCESSING', 'UNKNOWN'), 'Expected nonterminal payment observation')
        processing_payment = self.payment(processing_order['id'])
        require(processing_payment['status'] == 'PROCESSING', 'Delayed Payment must persist PROCESSING')
        require(self.reservation(processing_order['id'])['status'] == 'RESERVED', 'Processing payment released stock')
        self.restart('payment', 'processing-recovery', PAYMENT_SIMULATION_OUTCOME='FAILED', PAYMENT_SIMULATION_DELAY_SECONDS='0')
        processed = self.until_order(processing_order['id'], processing_token, {'PAID'})
        require(self.payment(processing_order['id'])['id'] == processing_payment['id'] and self.payment(processing_order['id'])['status'] == 'SUCCESS', 'Restart resampled planned outcome')
        self.restart('payment', 'default', PAYMENT_SIMULATION_OUTCOME='SUCCESS', PAYMENT_SIMULATION_DELAY_SECONDS='0')
        self.end_experiment(processing_event, 'Same persistent payment settled SUCCESS after restart despite different default; default restored')
        self.record('PROCESSING preserves RESERVED Inventory; durable planned outcome/resolveAt survives Payment restart', orderId=processed['id'])

        self.current = 'disabled user commands and independent background reconciliation'
        disable_event = self.experiment('disabled-user-reconcile', 'order', 'User disabled after accepted persistent delayed payment')
        self.restart('payment', 'disable-user-processing', PAYMENT_SIMULATION_OUTCOME='SUCCESS', PAYMENT_SIMULATION_DELAY_SECONDS='10')
        disable_uid, disable_token, disable_item, disable_cart, disable_order = self.fresh_order(admin)
        self.pay(disable_token, disable_order)
        disable_user = self.call('user', 'GET', '/api/users/me', token=disable_token)
        disabled = self.call('user', 'PATCH', '/api/admin/users/' + disable_uid + '/status',
                             {'status': 'DISABLED', 'expectedVersion': disable_user['version']}, token=admin, idem='disable:' + str(uuid.uuid4()))
        self.call('order', 'POST', '/api/orders', {'cartVersion': disable_cart['version']}, token=disable_token,
                  idem='disabled-create:' + str(uuid.uuid4()), expected=403, code='USER_DISABLED')
        self.call('order', 'POST', '/api/orders/' + disable_order['id'] + '/pay', {}, token=disable_token,
                  idem='disabled-pay:' + str(uuid.uuid4()), expected=403, code='USER_DISABLED')
        disabled_paid = self.until_order(disable_order['id'], disable_token, {'PAID'})
        require(self.payment(disable_order['id'])['status'] == 'SUCCESS' and self.reservation(disable_order['id'])['status'] == 'CONFIRMED',
                'User status check incorrectly stopped already accepted background payment reconciliation')
        self.call('user', 'PATCH', '/api/admin/users/' + disable_uid + '/status', {'status': 'ACTIVE', 'expectedVersion': disabled['version']},
                  token=admin, idem='enable:' + str(uuid.uuid4()))
        self.restart('payment', 'disable-recovery', PAYMENT_SIMULATION_OUTCOME='SUCCESS', PAYMENT_SIMULATION_DELAY_SECONDS='0')
        self.end_experiment(disable_event, 'Accepted payment reconciled without user authorization; User re-enabled and Payment defaults restored')
        self.record('Disabled users receive 403 on new Order/pay while previously accepted Payment reconciles independently', orderId=disabled_paid['id'])

        self.current = 'actual HTTP timeout after backend success'
        _, timeout_token, timeout_item, _, timeout_order = self.fresh_order(admin)
        timeout_event = self.experiment('response-timeout', 'order', 'Loopback proxy delays complete real Payment response by 5s; gate bounded at 12s', proxyPort=self.proxy_port)
        self.proxy.delay_until = time.monotonic() + 12
        try:
            unknown = self.pay(timeout_token, timeout_order)
            require(unknown['paymentStatus'] == 'UNKNOWN' and unknown['status'] in ('PAYMENT_RECONCILING', 'PAYING'), 'HTTP timeout must remain UNKNOWN/reconciling')
            backend_payment = self.payment(timeout_order['id'])
            require(backend_payment['status'] == 'SUCCESS', 'Actual backend Payment must have succeeded before lost response')
            require(self.reservation(timeout_order['id'])['status'] == 'RESERVED' and self.stock(timeout_item['id'])[:3] == (4, 1, 0), 'UNKNOWN payment must retain reservation')
            self.record('Actual Order HTTP read timeout after real Payment SUCCESS leaves UNKNOWN and Inventory RESERVED', orderId=timeout_order['id'], backendPaymentId=backend_payment['id'])
        finally:
            self.proxy.delay_until = 0
        timeout_paid = self.until_order(timeout_order['id'], timeout_token, {'PAID'})
        require(self.stock(timeout_item['id'])[:3] == (4, 0, 1), 'Recovered timeout payment confirmation incorrect')
        self.end_experiment(timeout_event, 'Delay gate cleared; durable reconciliation queried real SUCCESS and confirmed stock')
        self.record('HTTP response-loss reconciliation converges to PAID without duplicate Payment', orderId=timeout_paid['id'])

        self.current = 'real Payment outage and Order restart recovery'
        _, outage_token, outage_item, _, outage_order = self.fresh_order(admin)
        outage_event = self.experiment('payment-outage', 'payment', 'Only test-owned Payment JVM stopped; MySQL continues')
        self.stop('payment')
        unknown = self.pay(outage_token, outage_order)
        require(unknown['paymentStatus'] == 'UNKNOWN', 'Connection failure must be UNKNOWN')
        require(self.reservation(outage_order['id'])['status'] == 'RESERVED', 'Outage released unknown reservation')
        self.restart('order', 'reconciliation-recovery')
        self.start('payment', 'outage-recovery')
        self.ready('payment')
        recovered = self.until_order(outage_order['id'], outage_token, {'PAID'})
        require(self.stock(outage_item['id'])[:3] == (4, 0, 1), 'Restart/outage did not recover exactly once')
        self.end_experiment(outage_event, 'Order restarted with durable tasks; Payment restarted; stock confirmed once')
        self.record('Payment outage keeps UNKNOWN/RESERVED; Order and Payment restart recover durable reconciliation work', orderId=recovered['id'])

        self.current = 'Inventory success then Order local save rollback compensation'
        rollback_event = self.experiment('reserve-save-rollback', 'order', 'One explicitly opted-in local persistence rollback after real Inventory reserve')
        self.restart('order', 'reserve-save-rollback', ORDER_FAIL_AFTER_RESERVE_ONCE='true')
        rollback_uid, rollback_token = self.user()
        rollback_item = self.product(admin, 4)
        rollback_cart = self.cart_add(rollback_token, rollback_item, 2)
        status, result = self.create(rollback_token, rollback_cart)
        rollback_id = result['id'] if status != 409 else result['details']['orderId']
        rollback_order = self.until_order(rollback_id, rollback_token, {'CREATE_FAILED'})
        rollback_reservation = self.reservation(rollback_id)
        require(rollback_order['failureCode'] == 'ORDER_SAVE_FAILED' and rollback_reservation['items'] == [{'productId': rollback_item['id'], 'quantity': 2}],
                'Expected actual successful reservation retained after injected Order persistence rollback')
        require(rollback_reservation['status'] == 'RELEASED' and self.stock(rollback_item['id'])[:3] == (4, 0, 0), 'Reserve/save rollback leaked stock')
        require(self.payment(rollback_id)['status'] == 'CLOSED', 'Create failure must close Payment before release')
        self.restart('order', 'fault-disabled', ORDER_FAIL_AFTER_RESERVE_ONCE='false')
        self.end_experiment(rollback_event, 'New persisted compensation intent closed Payment and released reservation; opt-in disabled')
        self.record('Real Inventory reservation followed by injected Order save rollback compensates through durable close/release tasks', orderId=rollback_order['id'])

        self.current = 'durable six-service state and request/trace evidence'
        require(self.call('order', 'GET', '/api/orders/' + paid['id'], token=token)['status'] == 'PAID', 'Paid Order not durable')
        require(self.payment(paid['id'])['id'] == payment['id'], 'Payment identity not durable')
        require(self.reservation(paid['id'])['status'] == 'CONFIRMED', 'Confirmed reservation not durable')
        self.record('Order/Payment restart preserves paid identities, terminal states and inventory confirmation')

        self.current = 'Order and Payment independent startup with all other business processes offline'
        for service in reversed(SERVICES):
            self.stop(service)
        standalone = []
        for service in ('order', 'payment'):
            self.start(service, 'standalone')
            self.ready(service)
            require(set(self.processes) == {service}, 'Standalone startup unexpectedly has other business JVMs')
            standalone.append({'service': service, 'pid': self.processes[service].pid, 'otherBusinessJvms': 0})
            self.stop(service)
        self.record('Order and Payment each independently start healthy while all five business dependencies are offline', applications=standalone)

    def finish(self, error=None):
        if self.proxy:
            self.proxy.close()
        for service in reversed(SERVICES):
            self.stop(service)
        for log in self.logs:
            log.close()
        for path in self.run.glob('*.log'):
            value = path.read_text(encoding='utf-8', errors='replace')
            for secret in sorted(self.redactions, key=len, reverse=True):
                value = value.replace(secret, '[REDACTED]')
            value = re.sub(r'eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+', '[REDACTED_JWT]', value)
            path.write_text(value, encoding='utf-8', newline='\n')
        matched = []
        for log in self.run.glob('*.log'):
            for line in log.read_text(encoding='utf-8', errors='replace').splitlines():
                correlated = is_request_trace(line, self.trace_id)
                if correlated or re.search(r'\bfault\b', line, re.I):
                    matched.append({'log': log.name, 'correlatedRequest': correlated, 'line': line[:2000]})
        if error is None:
            try:
                self.current = 'post-run process cleanup and actual trace correlation verification'
                for service, port in self.ports.items():
                    with socket.socket() as sock:
                        sock.settimeout(1)
                        require(sock.connect_ex(('127.0.0.1', port)) != 0, service + ': own JVM listener still running')
                for host, port, _ in set(self.endpoints.values()):
                    with socket.create_connection((host, port), timeout=2):
                        pass
                require(any(row['correlatedRequest'] for row in matched), 'Actual correlated request log missing')
                self.record('Only validation JVMs stopped; existing local MySQL listeners remain available; actual trace correlation verified')
            except Exception as final_failure:
                error = final_failure
        report = {'result': 'FAIL' if error else 'PASS', 'timeUtc': utc(),
                  'jvmTimezone': self.jvm_timezone,
                  'scope': 'Six independent business JVMs, six real MySQL schemas, genuine cross-service HTTP and bounded local failure experiments',
                  'retainedBusinessTestData': True, 'checks': self.checks,
                  'serviceLogs': sorted(path.name for path in self.run.glob('*.log')),
                  'httpRequests': self.http, 'experiments': self.experiments,
                  'paymentProxyEvents': self.proxy.events if self.proxy else [],
                  'traceEvidenceType': 'W3C traceparent and structured request logs; not a Jaeger/OpenTelemetry span export',
                  'correlatedLogLines': matched}
        if error:
            report.update({'failedDuring': self.current, 'errorType': type(error).__name__})
        evidence_path = self.run / 'evidence.json'
        evidence_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')
        print('Evidence: ' + str(evidence_path), flush=True)
        return error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', type=Path, default=ROOT / '.env')
    parser.add_argument('--mysql-client', type=Path, default=Path('C:/Program Files/MySQL/MySQL Server 8.0/bin/mysql.exe'))
    parser.add_argument('--java-home', type=Path, default=Path('D:/JDK/JDK21'))
    parser.add_argument('--jar-root', type=Path, default=ROOT, help='Root containing packaged service modules')
    parser.add_argument('--jvm-timezone', default='UTC', help='JVM default timezone for every validation service process')
    args = parser.parse_args()
    acceptance = Acceptance(args)
    error = None
    try:
        acceptance.run_checks()
    except Exception as failure:
        error = failure
    finally:
        try:
            error = acceptance.finish(error)
        except Exception as cleanup_failure:
            if error is None:
                error = cleanup_failure
    if error:
        if isinstance(error, AssertionError):
            print('FAIL: ' + str(error), flush=True)
        else:
            print('FAIL: ' + type(error).__name__ + ' during ' + acceptance.current + '; inspect retained redacted logs', flush=True)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
