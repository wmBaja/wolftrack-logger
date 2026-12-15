#!/bin/bash
# Sources the .env file and configures the CAN interfaces accordingly

# Find the project root (parent of the scripts directory)
WORKING_DIR="$(dirname "$(dirname "$(readlink -f "$0")")")"
ENV_FILE="$WORKING_DIR/.env"

# Default values
BITRATE=1000000
FD_ON=false
DBITRATE=2000000

if [ -f "$ENV_FILE" ]; then
    # Source .env, ignoring comments and empty lines
    set -a
    source <(grep -v '^[[:space:]]*#' "$ENV_FILE" | grep -v '^[[:space:]]*$')
    set +a
fi

# Override with environment variables if set
BITRATE=${CAN_BITRATE:-$BITRATE}
FD_ON=${CAN_FD:-$FD_ON}
DBITRATE=${CAN_DATA_BITRATE:-$DBITRATE}

setup_can() {
    local IFACE=$1
    
    # Check if interface exists before trying to configure
    if ! ip link show $IFACE > /dev/null 2>&1; then
        return 1
    fi

    # Bring interface down first to allow configuration changes
    ip link set $IFACE down 2>/dev/null || true
    
    # Configure bitrate and FD modes
    # Ensure variables are treated as lowercase strings for comparison
    if [ "${FD_ON,,}" = "true" ]; then
        ip link set $IFACE type can bitrate $BITRATE fd on dbitrate $DBITRATE
    else
        ip link set $IFACE type can bitrate $BITRATE
    fi
    
    # Bring interface up
    ip link set $IFACE up
}

echo "Configuring CAN interfaces (Bitrate: $BITRATE, FD: $FD_ON)..."

FOUND_IFACE=false

setup_can can0 && { echo "can0 configured successfully."; FOUND_IFACE=true; } || echo "can0 not found or failed to configure."
setup_can can1 && { echo "can1 configured successfully."; FOUND_IFACE=true; } || echo "can1 not found or failed to configure."

if [ "$FOUND_IFACE" = false ]; then
    echo "No physical CAN interface found. vcan0 will provide local virtual CAN."
fi

# Always provide vcan0, including when physical CAN interfaces are present.
# SocketCAN vcan is shared by the separate GPS and logger services.
modprobe vcan || { echo "ERROR: Failed to load vcan module."; exit 1; }
if ! ip link show vcan0 > /dev/null 2>&1; then
    ip link add dev vcan0 type vcan || { echo "ERROR: Failed to create vcan0."; exit 1; }
else
    ip link set dev vcan0 down 2>/dev/null || true
fi

if [ "${FD_ON,,}" = "true" ]; then
    ip link set dev vcan0 mtu 72 || { echo "ERROR: Failed to enable CAN-FD MTU on vcan0."; exit 1; }
else
    ip link set dev vcan0 mtu 16 || { echo "ERROR: Failed to set CAN 2.0 MTU on vcan0."; exit 1; }
fi

ip link set dev vcan0 up && echo "vcan0 configured successfully for GPS frames." || { echo "ERROR: Failed to bring up vcan0."; exit 1; }

exit 0
