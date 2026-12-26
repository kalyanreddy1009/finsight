import { useEffect, useRef, useState } from "react";
import { listDevices, type Device } from "../../api/devices";
import { LoadError } from "../../components/LoadError";
import { useLoader } from "../../hooks/useLoader";
import { DeviceRow } from "./DeviceRow";
import { signedInDevices } from "./deviceList";
import { SignOutDeviceDialog } from "./SignOutDeviceDialog";

interface DeviceListProps {
  devices: readonly Device[];
  onSignOut: (device: Device) => void;
}

function DeviceList({ devices, onSignOut }: DeviceListProps) {
  const shown = signedInDevices(devices);
  if (shown.length === 0) {
    return (
      <div className="panel">
        <p>No signed-in devices to show.</p>
      </div>
    );
  }
  const onlyThisDevice = shown.every((device) => device.is_current);
  return (
    <div className="panel privacy-panel">
      <ul className="privacy-rows" aria-labelledby="privacy-devices-title">
        {shown.map((device) => (
          <DeviceRow key={device.id} device={device} onSignOut={onSignOut} />
        ))}
      </ul>
      {onlyThisDevice ? <p className="caption privacy-only">Only this device is signed in.</p> : null}
    </div>
  );
}

function DeviceSkeleton() {
  return (
    <div className="panel" aria-busy="true">
      <p className="visually-hidden">Loading devices…</p>
      <div className="skeleton skeleton-line" aria-hidden="true" />
      <div className="skeleton skeleton-line" aria-hidden="true" />
      <div className="skeleton skeleton-line" aria-hidden="true" />
    </div>
  );
}

export function DevicesSection() {
  // No cache key: this list guards access, so every visit asks the server again.
  const { state, reload, update } = useLoader(listDevices);
  const [target, setTarget] = useState<Device | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const [signedOutCount, setSignedOutCount] = useState(0);
  const headingRef = useRef<HTMLHeadingElement>(null);

  // The signed-out row and its button are gone, so focus moves to the heading. A parent effect runs after the
  // dialog's own effect, so the dialog's focus return cannot override this.
  useEffect(() => {
    if (signedOutCount > 0) {
      headingRef.current?.focus();
    }
  }, [signedOutCount]);

  function openConfirm(device: Device) {
    setAnnouncement("");
    setTarget(device);
  }

  function handleSignedOut(device: Device, alreadyGone: boolean) {
    setTarget(null);
    setAnnouncement(`${device.device_name} was ${alreadyGone ? "already " : ""}signed out.`);
    setSignedOutCount((count) => count + 1);
    update((devices) => devices.filter((other) => other.id !== device.id));
    reload();
  }

  return (
    <section className="privacy-block" aria-labelledby="privacy-devices-title">
      <h2 id="privacy-devices-title" className="section-title" ref={headingRef} tabIndex={-1}>
        Signed-in devices
      </h2>
      <p className="caption privacy-status" role="status">
        {announcement}
      </p>
      {state.status === "loading" ? <DeviceSkeleton /> : null}
      {state.status === "error" ? (
        <LoadError message="Could not load your devices. Check your connection and try again." onRetry={reload} />
      ) : null}
      {state.status === "ready" ? <DeviceList devices={state.data} onSignOut={openConfirm} /> : null}
      <SignOutDeviceDialog device={target} onClose={() => setTarget(null)} onSignedOut={handleSignedOut} />
    </section>
  );
}
