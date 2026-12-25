"""AuthenticationServices and ExtensionKit: signing in with Apple, passkeys, security keys and the system's web window, and views of other
programs' extensions. None of these exist outside macOS; a request ends with the error macOS gives when nothing can handle it."""

from __future__ import annotations

from .dispatch import later
from .foundation import fill_error, from_python, new_array, new_string
from .foundation_collections import _cls_new, _new
from .objc import KNOWN_STRING_CONSTANTS, Runtime, call_block, host_class

KINDS = ("PlatformPublicKeyCredential", "SecurityKeyPublicKeyCredential")
host_class("ASAuthorizationRequest", "NSObject")
for _name in ("ASAuthorization", "ASAuthorizationController", "ASAuthorizationAppleIDCredential", "ASPasswordCredential", "ASAuthorizationPublicKeyCredentialParameters",
              "ASAuthorizationWebBrowserPublicKeyCredentialManager", "ASWebAuthenticationSession", "ASPresentationAnchor",
              *(f"ASAuthorization{k}{w}" for k in KINDS for w in ("Provider", "Descriptor", "Registration", "Assertion")),
              "ASAuthorizationAppleIDProvider", "ASAuthorizationPasswordProvider"):
    host_class(_name, "NSObject")
for _name in ("ASAuthorizationOpenIDRequest", "ASAuthorizationPasswordRequest",
              *(f"ASAuthorization{k}{w}Request" for k in KINDS for w in ("Registration", "Assertion"))):
    host_class(_name, "ASAuthorizationRequest")
host_class("ASAuthorizationAppleIDRequest", "ASAuthorizationOpenIDRequest")
host_class("EXHostViewController", "NSViewController")
host_class("EXAppExtensionBrowserViewController", "NSViewController")
KNOWN_STRING_CONSTANTS.update({"_ASAuthorizationErrorDomain": "com.apple.AuthenticationServices.AuthorizationError",
                               "_ASWebAuthenticationSessionErrorDomain": "com.apple.AuthenticationServices.WebAuthenticationSession",
                               "_ASAuthorizationScopeFullName": "full_name", "_ASAuthorizationScopeEmail": "email"})
NOT_HANDLED = 1003


def _error(R: Runtime, domain: str, code: int, words: str) -> int:
    err = R.alloc(R.host("NSError"))
    return fill_error(R, err, new_string(R, domain), code, from_python(R, {"NSLocalizedDescription": words}))


def _keep(R: Runtime, obj: int, **values) -> int:
    bag = R.state.setdefault(("props", obj), {})
    for k, v in values.items():
        bag[k] = (v, 0.0)
    return obj


@_new("ASAuthorizationPlatformPublicKeyCredentialProvider", "initWithRelyingPartyIdentifier:")
@_new("ASAuthorizationSecurityKeyPublicKeyCredentialProvider", "initWithRelyingPartyIdentifier:")
def _provider(R, obj, sel):
    R.ret(_keep(R, obj, relyingPartyIdentifier=R.x(2)))


def _request(kind: str, what: str):
    def make(R, obj, sel):
        new = R.alloc(R.host(f"ASAuthorization{kind}{what}Request"))
        R.ret(_keep(R, new, challenge=R.x(2), relyingPartyIdentifier=R.state.get(("props", obj), {}).get("relyingPartyIdentifier", (0,))[0]))
    return make


for _kind in KINDS:
    _new(f"ASAuthorization{_kind}Provider", "createCredentialRegistrationRequestWithChallenge:name:userID:",
         "createCredentialRegistrationRequestWithChallenge:displayName:name:userID:")(_request(_kind, "Registration"))
    _new(f"ASAuthorization{_kind}Provider", "createCredentialAssertionRequestWithChallenge:")(_request(_kind, "Assertion"))


@_new("ASAuthorizationAppleIDProvider", "createRequest")
def _apple_request(R, obj, sel):
    R.ret(R.alloc(R.host("ASAuthorizationAppleIDRequest")))


@_new("ASAuthorizationAppleIDProvider", "getCredentialStateForUserID:completion:")
def _apple_state(R, obj, sel):
    call_block(R, R.x(3), 2, 0)                           # not found


@_new("ASAuthorizationController", "initWithAuthorizationRequests:")
def _controller(R, obj, sel):
    R.ret(_keep(R, obj, authorizationRequests=R.send(R.x(2), "copy")))


@_new("ASAuthorizationController", "performRequests", "performRequestsWithOptions:", "performAutoFillAssistedRequests")
def _perform(R, obj, sel):
    delegate = R.state.get(("props", obj), {}).get("delegate", (0,))[0]
    told = "authorizationController:didCompleteWithError:"

    def fail():
        if delegate and R.responds(delegate, told):
            R.send(delegate, told, obj, _error(R, "com.apple.AuthenticationServices.AuthorizationError", NOT_HANDLED,
                                               "Signing in this way is not available on this computer."))
    later(R, 0.0, fail)


@_new("ASAuthorizationController", "cancel")
@_new("ASWebAuthenticationSession", "cancel")
def _cancel(R, obj, sel):
    pass


for _key in ("delegate", "presentationContextProvider"):
    for _cls in ("ASAuthorizationController", "ASWebAuthenticationSession"):
        @_new(_cls, _key)
        def _get(R, obj, sel):
            R.ret(R.state.get(("props", obj), {}).get(sel, (0,))[0])

        @_new(_cls, f"set{_key[0].upper()}{_key[1:]}:")
        def _set(R, obj, sel, k=_key):
            _keep(R, obj, **{k: R.x(2)})


@_new("ASWebAuthenticationSession", "initWithURL:callbackURLScheme:completionHandler:", "initWithURL:callback:completionHandler:")
def _web(R, obj, sel):
    R.ret(_keep(R, obj, completion=R.send(R.x(4), "copy") if R.x(4) else 0))


@_new("ASWebAuthenticationSession", "canStart")
def _web_can(R, obj, sel):
    R.ret(0)


@_new("ASWebAuthenticationSession", "start")
def _web_start(R, obj, sel):
    block = R.state.get(("props", obj), {}).get("completion", (0,))[0]
    if block:
        later(R, 0.0, lambda: call_block(R, block, 0, _error(R, "com.apple.AuthenticationServices.WebAuthenticationSession", 2,
                                                             "There is no window for signing in on this computer.")))
    R.ret(0)


@_cls_new("ASAuthorizationWebBrowserPublicKeyCredentialManager", "isDeviceConfiguredForPasskeys")
def _passkeys(R, cls, sel):
    R.ret(0)


@_new("ASAuthorizationWebBrowserPublicKeyCredentialManager", "authorizationStateForPlatformCredentials")
def _passkey_state(R, obj, sel):
    R.ret(1)                                              # denied


@_new("ASAuthorizationWebBrowserPublicKeyCredentialManager", "requestAuthorizationForPublicKeyCredentials:")
def _passkey_ask(R, obj, sel):
    call_block(R, R.x(2), 1)


@_new("ASAuthorizationWebBrowserPublicKeyCredentialManager", "platformCredentialsForRelyingParty:completionHandler:")
def _passkey_list(R, obj, sel):
    call_block(R, R.x(3), new_array(R, []))
