# Network policy faults

## Symptoms

Pods are Running and ready, and no container is restarting, but
traffic between services fails. The calling service logs connection
timed out, connection refused, or no route to host when it dials the
service it depends on. The target service itself looks healthy: its
pods are ready and its own logs show nothing wrong. A policy fault
hides in the space between two healthy pods, so a check that looks
at one pod at a time finds nothing.

## Checks

Confirm the target is actually listening before blaming the policy.
Call the target service from the calling pod by hand and see whether
the port answers at all. A connection refused answer means nothing
is listening on that port, which is a target problem, not a policy
problem. A connection timed out answer with a healthy target points
at traffic being dropped between the pods, which is where a policy
belongs in the list of suspects.

Read the NetworkPolicy objects in both namespaces. A policy that
selects the target pods controls which callers may reach them, and
a policy that selects the caller pods controls which destinations
they may dial. Check the pod labels against the selectors in each
policy: a label that changed in the latest deployment silently
moves a pod out of the allow rule that used to cover it. Check
whether the policy allows the port the caller dials, and whether it
allows DNS, since a pod that cannot resolve the service name fails
before it ever dials the target.

Check what changed. A policy fault that starts right after a
deployment is usually a label or a namespace the new pods carry.
One that starts after a policy edit is usually the edit itself:
a selector narrowed, a port dropped, or an allow rule that used to
cover the caller removed.

## Fix

Open the missing allow rule in the policy, then confirm the call
succeeds from the calling pod. Keep the rule narrow: allow the
calling pods by label, the target pods by label, and only the port
the caller needs. If the target was not listening, fix the target
instead and leave the policy alone. The sample checkout-api, for
example, times out dialing payments-api while both pods are ready,
so the fix starts with the policies in the production namespace,
not with either deployment. Watch the caller succeed on repeated
calls before calling it resolved.

## Prevention

Test connectivity between services after every policy change, from
the calling pod to the target service, before the change reaches
production. Keep a short list of the calls each service is allowed
to make and review it when a service gains a new dependency, so the
policy is written from the dependency list instead of guessed after
the failure. Name policies after the traffic they allow, so the
next reader can see what each rule is for without reading the
selectors.
