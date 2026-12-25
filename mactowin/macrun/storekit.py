"""StoreKit: there is no App Store here. Nothing can be bought, no product is known, nothing was bought before."""

from __future__ import annotations

from .foundation import fill_error, from_python, new_array, new_string
from .objc import KNOWN_STRING_CONSTANTS, Runtime, classmethod_, host_class, method

for _name, _super in (("SKPaymentQueue", "NSObject"), ("SKRequest", "NSObject"), ("SKProductsRequest", "SKRequest"),
                      ("SKReceiptRefreshRequest", "SKRequest"), ("SKPayment", "NSObject"), ("SKMutablePayment", "SKPayment"),
                      ("SKProduct", "NSObject"), ("SKPaymentTransaction", "NSObject"), ("SKStoreReviewController", "NSObject")):
    host_class(_name, _super)

KNOWN_STRING_CONSTANTS["_SKErrorDomain"] = "SKErrorDomain"
STORE_NOT_AVAILABLE = 5                                   # SKErrorStoreProductNotAvailable


def _error(R: Runtime) -> int:
    err = R.alloc(R.host("NSError"))
    return fill_error(R, err, new_string(R, "SKErrorDomain"), STORE_NOT_AVAILABLE,
                      from_python(R, {"NSLocalizedDescription": "The App Store is not available on this computer."}))


@classmethod_("SKPaymentQueue", "defaultQueue")
def _queue(R, cls, sel):
    if "payment-queue" not in R.data_cells:
        R.data_cells["payment-queue"] = R.alloc(R.by_addr[cls])
    R.ret(R.data_cells["payment-queue"])


@classmethod_("SKPaymentQueue", "canMakePayments")
def _can_pay(R, cls, sel):
    R.ret(0)


@method("SKPaymentQueue", "transactions", "transactionObservers")
def _transactions(R, obj, sel):
    R.ret(new_array(R, []))


@method("SKPaymentQueue", "addTransactionObserver:", "removeTransactionObserver:")
def _observers(R, obj, sel):
    seen = R.data_cells.setdefault("payment-observers", [])
    if sel.startswith("add"):
        seen.append(R.x(2))
    elif R.x(2) in seen:
        seen.remove(R.x(2))


@method("SKPaymentQueue", "addPayment:", "finishTransaction:")
def _pay(R, obj, sel):
    pass


@method("SKPaymentQueue", "restoreCompletedTransactions", "restoreCompletedTransactionsWithApplicationUsername:")
def _restore(R, obj, sel):
    _later(R, lambda: [R.send(o, "paymentQueue:restoreCompletedTransactionsFailedWithError:", obj, _error(R))
                       for o in list(R.data_cells.get("payment-observers", []))
                       if R.responds(o, "paymentQueue:restoreCompletedTransactionsFailedWithError:")])


def _later(R: Runtime, fn) -> None:
    from .appkit import app_state

    b = app_state(R).backend
    if b is not None:
        b.after(0.0, fn)
    else:
        fn()


@method("SKProductsRequest", "initWithProductIdentifiers:")
def _request_init(R, obj, sel):
    R.ret(obj)


@method("SKRequest", "setDelegate:")
def _set_delegate(R, obj, sel):
    R.state[("request-delegate", obj)] = R.x(2)


@method("SKRequest", "delegate")
def _delegate(R, obj, sel):
    R.ret(R.state.get(("request-delegate", obj), 0))


@method("SKRequest", "cancel")
def _cancel(R, obj, sel):
    R.state[("request-delegate", obj)] = 0


@method("SKRequest", "start")
def _start(R, obj, sel):
    def fail():
        d = R.state.get(("request-delegate", obj), 0)
        if d and R.responds(d, "request:didFailWithError:"):
            R.send(d, "request:didFailWithError:", obj, _error(R))
    _later(R, fail)


@classmethod_("SKStoreReviewController", "requestReview")
def _review(R, cls, sel):
    pass
