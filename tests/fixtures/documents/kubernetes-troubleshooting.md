# ExampleCloud Kubernetes Troubleshooting

> SYNTHETIC DEVELOPMENT DATA - not an official ExampleCloud procedure.

## Pod stuck in CrashLoopBackOff
A pod in **CrashLoopBackOff** starts, crashes and is restarted repeatedly.

1. Run `kubectl describe pod <name>` and read the Events section.
2. Run `kubectl logs <name> --previous` to see the logs of the crashed container.
3. Common causes: wrong command or environment variables, missing ConfigMap or Secret, failing liveness probe, or OOMKilled.

## Node NotReady
A node in **NotReady** state does not accept new pods.

- Check the kubelet with `systemctl status kubelet` on the node.
- Check disk pressure and memory pressure with `kubectl describe node <node>`.
- Make sure the node can reach the control plane API on port 6443.

## ImagePullBackOff
The image name or tag is wrong, or the registry needs credentials. Create an image pull secret and reference it in the pod spec.

## Service not reachable
Check that the Service selector matches the pod labels with `kubectl get endpoints <service>`. If the endpoint list is empty, the selector is wrong.
