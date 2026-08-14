# chan-hopper

[![Python](https://img.shields.io/badge/Python-3.8+-blue.svg)](https://www.python.org/downloads/)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Code Style](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)
[![Type Checker](https://img.shields.io/badge/type%20checker-Pyre-orange.svg)](https://pyre-check.org/)

Automated WiFi channel performance testing tool for UniFi access points. Chan-hopper systematically tests wireless channels by switching AP configurations, verifying connectivity, and running iperf3 throughput tests to identify optimal channels.

## Table of Contents

- [Features](#features)
- [Prerequisites](#prerequisites)
- [Installation](#installation)
- [Usage](#usage)
- [Results Format](#results-format)
- [Architecture](#architecture)
- [Configuration](#configuration)
- [Testing](#testing)
- [Development Guidelines](#development-guidelines)
- [Known Limitations](#known-limitations)
- [Security Considerations](#security-considerations)
- [Contributing](#contributing)
- [Support](#support)
- [License](#license)

---

## Features

- **Automated Channel Testing**: Systematically tests all WiFi channels in 2.4GHz and 5GHz bands
- **UniFi Controller Integration**: Uses Ubiquiti UniFi controller API for AP configuration management
- **Dual Testing Modes**:
  - **Wireless Mode**: Tests via NetworkManager-connected client device
  - **Wired Mode**: Tests via SSH-connected remote verification
- **Real-time Performance Metrics**: Runs iperf3 throughput tests on each channel
- **JSON Results Export**: Saves detailed test results for analysis and reporting
- **Debug Mode**: Dry-run capability for testing without hardware
- **Connection Verification**: Uses ping and SSH to confirm channel switches
- **Best Channel Tracking**: Automatically identifies and reports highest-performing channel

### Key Capabilities

- Supports 2.4GHz channels 1-11
- Supports 5GHz channels 36-165 (including DFS channels)
- Configurable test duration per channel
- Automatic reconnection handling for NetworkManager
- Cross-platform Linux support

---

## Prerequisites

### System Requirements

- **Operating System**: Linux (tested on Ubuntu/Debian)
- **Python**: 3.8 or higher
- **Permissions**: Root/sudo access for NetworkManager and network operations

### External Dependencies

| Dependency | Purpose | Installation |
|------------|---------|--------------|
| [NetworkManager](https://wiki.gnome.org/Projects/NetworkManager) | WiFi connection management | `apt install network-manager` |
| [iw](https://wireless.wiki.kernel.org/en/users/documentation/iw) | WiFi channel detection | `apt install iw` |
| [iperf3](https://iperf.fr/) | Throughput testing | `apt install iperf3` |
| UniFi Controller | AP management API | Ubiquiti software |

### Python Dependencies

Install from `requirements.txt`:

```bash
pip install -r requirements.txt
```

Core dependencies include:
- `click` - CLI framework
- `requests` - HTTP client for UniFi API
- `paramiko` - SSH client for remote verification
- `iperf3` - Python iperf3 bindings
- `icmplib` - ICMP ping library
- `pyre-check` - Static type checker (development)

---

## Installation

### 1. Clone the Repository

```bash
git clone https://github.com/your-org/chan-hopper.git
cd chan-hopper
```

### 2. Install Python Dependencies

```bash
pip install -r requirements.txt
```

### 3. Verify Installation

Run the test suite:

```bash
make check
```

Or run tests directly:

```bash
python test.py
```

### 4. Configure Authentication

Before running tests, authenticate with your UniFi controller:

```bash
python main.py auth --unifi-host <controller-host> --user <username>
```

You will be prompted for your password. Credentials are stored securely in `~/.config/chan-hopper.json`.

---

## Usage

### Command Structure

Chan-hopper provides three main commands via Click CLI:

```bash
python main.py <command> [options]
```

### Commands

#### 1. `auth` - Authenticate with UniFi Controller

Stores authentication cookies for subsequent API calls.

```bash
python main.py auth --unifi-host <host> --user <username>
```

**Options:**

| Option | Required | Description |
|--------|----------|-------------|
| `--unifi-host` | Yes | Hostname of the UniFi controller |
| `--user` | Yes | UniFi controller username |

**Example:**

```bash
python main.py auth --unifi-host unifi-controller.noir.lan --user admin
# Enter password when prompted
```

#### 2. `test-from-client` - Wireless Testing Mode

Runs channel tests from a NetworkManager-connected client device.

```bash
python main.py test-from-client \
  --ap-id <device-id> \
  --unifi-host <controller-host> \
  --iperf-host <server-host> \
  --mode <2|5> \
  --nm-uuid <connection-uuid> \
  [--time <seconds>] \
  [--debug]
```

**Options:**

| Option | Required | Default | Description |
|--------|----------|---------|-------------|
| `--ap-id` | Yes | - | Access Point device ID in UniFi controller |
| `--unifi-host` | Yes | - | UniFi controller hostname |
| `--iperf-host` | Yes | - | iperf3 server hostname |
| `--mode` | Yes | - | Band: `2` for 2.4GHz, `5` for 5GHz |
| `--nm-uuid` | Yes | - | NetworkManager connection UUID |
| `--time` | No | 90 | Test duration in seconds per channel |
| `--debug` | No | False | Dry-run mode without hardware |

**Examples:**

2.4GHz wireless test:

```bash
python main.py test-from-client \
  --ap-id 5de8531246e0fb00f79da35c \
  --unifi-host unifi-controller.noir.lan \
  --iperf-host rpi3.lan \
  --mode 2 \
  --nm-uuid d9225f27-b7b1-4181-9388-728522d7dff1
```

5GHz wireless test:

```bash
python main.py test-from-client \
  --ap-id 5de8531246e0fb00f79da35c \
  --unifi-host unifi-controller.noir.lan \
  --iperf-host rpi3.lan \
  --mode 5 \
  --nm-uuid a04d7a33-fb6d-418c-bf4f-0e640e390e1e
```

#### 3. `test-from-wired` - Wired Testing Mode

Runs channel tests with SSH-based remote verification (no NetworkManager needed).

```bash
python main.py test-from-wired \
  --ap-id <device-id> \
  --unifi-host <controller-host> \
  --iperf-host <server-host> \
  --mode <2|5> \
  [--time <seconds>] \
  [--debug]
```

**Options:**

| Option | Required | Default | Description |
|--------|----------|---------|-------------|
| `--ap-id` | Yes | - | Access Point device ID |
| `--unifi-host` | Yes | - | UniFi controller hostname |
| `--iperf-host` | Yes | - | iperf3 server hostname |
| `--mode` | Yes | - | Band: `2` for 2.4GHz, `5` for 5GHz |
| `--time` | No | 90 | Test duration per channel |
| `--debug` | No | False | Dry-run mode |

**Example:**

```bash
python main.py test-from-wired \
  --ap-id 5de8531246e0fb00f79da35c \
  --unifi-host unifi-controller.noir.lan \
  --iperf-host noir.lan \
  --mode 2
```

### Debug Mode

Use `--debug` for testing without actual hardware:

```bash
python main.py test-from-wired \
  --ap-id 5de8531246e0fb00f79da35c \
  --unifi-host unifi-controller.noir.lan \
  --iperf-host noir.lan \
  --mode 2 \
  --time 1 \
  --debug
```

Debug mode:
- Skips actual API calls
- Uses mock responses
- Does not modify AP configuration
- Does not run real iperf3 tests

### Makefile Targets

Development helpers:

```bash
# Run debug test
make debug

# Run full check (format, type check, tests)
make check
```

---

## Results Format

### Output Files

Test results are saved to `results.<timestamp>.json` in the current directory.

### JSON Structure

```json
{
  "1": {
    "end": {
      "sum_received": {
        "bits_per_second": 12345678
      },
      "sum_sent": {
        "bits_per_second": 12345678
      }
    }
  },
  "2": {
    "end": {
      "sum_received": {
        "bits_per_second": 23456789
      },
      "sum_sent": {
        "bits_per_second": 23456789
      }
    }
  },
  "best": 23456789,
  "best_chan": 2
}
```

### Fields Explanation

| Field | Type | Description |
|-------|------|-------------|
| `<channel>` | object | Results for each tested channel |
| `end.sum_received.bits_per_second` | int | Received throughput in bps |
| `end.sum_sent.bits_per_second` | int | Sent throughput in bps |
| `best` | int | Highest throughput achieved (bps) |
| `best_chan` | int | Channel with best performance |

### Example Console Output

```
-- Loading auth: done

#### Testing channel: 1
-- Waiting for channel switch 1: done
-- Waiting for ping: done
-- Running test: done, curr: 12.35 Mbs, best: 12.35 Mbs on 1

#### Testing channel: 2
-- Waiting for channel switch 2: done
-- Waiting for ping: done
-- Running test: done, curr: 23.45 Mbs, best: 23.45 Mbs on 2

Done!
Run took 180.50s
Wrote results to: results.1704067200.json
```

---

## Architecture

### Component Overview

```
chan-hopper/
├── main.py              # CLI entry point
├── lib/
│   ├── client.py        # UniFi API client
│   ├── nm.py            # NetworkManager integration
│   ├── remote.py        # SSH remote verification
│   ├── tester.py        # iperf3 test runner
│   ├── pinger.py        # ICMP ping utility
│   └── utils.py         # Utility functions
├── test.py              # Unit tests
├── Makefile             # Build targets
└── requirements.txt     # Python dependencies
```

### Component Details

#### Client (`lib/client.py`)

Handles UniFi controller API communication:

- Authentication via `/api/login`
- Device statistics retrieval via `/api/s/default/stat/device`
- AP configuration updates via `/api/s/default/rest/device/<ap-id>`
- Cookie-based session management

#### NetworkManager (`lib/nm.py`)

Manages client-side WiFi connections:

- Connection activation/deactivation via `nmcli`
- Channel verification via `iw dev`
- Automatic reconnection on failures
- Polling with configurable intervals

#### Remote (`lib/remote.py`)

SSH-based channel verification:

- Paramiko SSH client for remote access
- Executes `iw <interface> info` on remote device
- Connection retry logic with timeout

#### Tester (`lib/tester.py`)

Runs throughput tests:

- iperf3 client integration
- Configurable test duration
- Results parsing and storage
- Best channel tracking

#### Pinger (`lib/pinger.py`)

Connectivity verification:

- ICMP ping via icmplib
- Waits for 0% packet loss
- Retry loop with progress indication

### Data Flow

```
1. User Command
   ↓
2. CLI (main.py)
   ↓
3. Auth → Client (lib/client.py)
   ↓
4. Channel Loop
   ├─ Client.change_chan() → UniFi API
   ├─ NM/Remote.wait_for_chan() → Verify switch
   ├─ Pinger.wait_for_ping() → Verify connectivity
   └─ Tester.run() → iperf3 test
   ↓
5. Results → JSON file
```

---

## Configuration

### Authentication File

After running `auth`, credentials are stored in:

```
~/.config/chan-hopper.json
```

**Format:**

```json
{
  "unifi_session": "abc123...",
  "csrf_token": "xyz789..."
}
```

**Security Notes:**

- File contains session cookies
- Protect with appropriate file permissions
- Do not commit to version control

### Environment Variables

No environment variables are currently required. All configuration is passed via CLI arguments.

### Default Values

| Parameter | Default |
|-----------|---------|
| Test duration (`--time`) | 90 seconds |
| Debug mode (`--debug`) | False |

---

## Testing

### Running Tests

```bash
python test.py
```

Or use the Makefile target:

```bash
make check
```

### Test Coverage

Current test suite covers:

- `Tester.run()` - Mock iperf3 test execution
- `Say` utility - Output formatting
- `Utils.mbps()` - Bandwidth conversion
- `Client.get_settings_data()` - AP configuration generation
- `Client.get_url()` - URL construction

### Debug Testing

Use debug mode for safe testing:

```bash
make debug
```

This runs a 1-second test against mock endpoints.

---

## Development Guidelines

### Code Style

- **Formatting**: Black (commit hash pinned in requirements.txt)
- **Type Checking**: Pyre
- **Linting**: Standard Python best practices

### Running Checks

```bash
# Format code
black .

# Type check
pyre

# Run tests
python test.py

# All checks
make check
```

### Adding New Features

1. Create feature branch
2. Implement changes
3. Add tests for new functionality
4. Run `make check`
5. Submit pull request

### Project Structure

Follow the existing module pattern:

- Place new utilities in `lib/`
- Keep CLI logic in `main.py`
- Use Click decorators for commands
- Follow existing naming conventions

---

## Known Limitations

### Current Limitations

1. **No Retry Logic for Authentication**
   - Session expiration requires re-running `auth`
   - No automatic token refresh mechanism

2. **Single Connection Mode**
   - Either wireless OR wired mode per run
   - Cannot test multiple clients simultaneously

3. **No Channel Conflict Detection**
   - Does not check for overlapping channel usage
   - User must manually avoid conflicting configurations

4. **Limited Error Recovery**
   - Test failures stop the entire run
   - No partial results aggregation

5. **SSH Key Requirements**
   - Wired mode requires passwordless SSH to remote hosts
   - Root user assumed for remote access

6. **No Parallel Testing**
   - Channels tested sequentially
   - Total time = channels × test duration

7. **Fixed Channel Lists**
   - 2.4GHz: Channels 1-11 only
   - 5GHz: Predefined channel list, no regional adaptation

8. **No Historical Comparison**
   - Results saved but not compared across runs
   - No trend analysis built-in

### Planned Improvements

- Automatic session refresh
- Parallel channel testing
- Regional channel adaptation
- Results comparison and reporting
- Enhanced error recovery

---

## Security Considerations

### Current Security Posture

⚠️ **Important**: This tool has known security limitations that should be addressed in production environments.

### Vulnerabilities

| Issue | Severity | Description |
|-------|----------|-------------|
| SSL Verification Disabled | High | All HTTPS requests use `verify=False` |
| Plaintext Credentials | Medium | Passwords entered at CLI (though not stored) |
| Session Storage | Medium | Cookies stored in plaintext JSON file |
| SSH Key Management | Medium | Relies on system SSH agent configuration |
| CSRF Token Hardcoded | Medium | Static CSRF token in headers |

### Recommendations

1. **Enable SSL Verification**
   - Configure UniFi controller with valid certificates
   - Remove `verify=False` from requests calls

2. **Secure Credential Storage**
   - Use keyring or encrypted storage for session data
   - Implement token rotation

3. **Dynamic CSRF Handling**
   - Fetch CSRF token from controller response
   - Do not hardcode in headers

4. **Network Isolation**
   - Run tests on isolated network segment
   - Limit controller API access

5. **Audit Logging**
   - Log all API calls for security review
   - Monitor for unauthorized access

### Secure Usage Pattern

```bash
# Use certificate-secured controller
python main.py auth --unifi-host unifi.secure.local --user admin

# Verify file permissions
chmod 600 ~/.config/chan-hopper.json

# Run on isolated test network
python main.py test-from-wired --unifi-host unifi.secure.local ...
```

---

## Contributing

### How to Contribute

1. **Fork the Repository**
   ```bash
   git clone https://github.com/your-username/chan-hopper.git
   cd chan-hopper
   ```

2. **Create a Feature Branch**
   ```bash
   git checkout -b feature/your-feature-name
   ```

3. **Make Changes**
   - Follow existing code style
   - Add tests for new functionality
   - Update documentation as needed

4. **Run Checks**
   ```bash
   make check
   ```

5. **Submit Pull Request**
   - Describe changes clearly
   - Reference any related issues
   - Ensure all tests pass

### Code Review Process

1. Submit PR with descriptive title
2. Maintainers review within 48 hours
3. Address feedback and iterate
4. Merge after approval

### Reporting Issues

When reporting bugs, include:

- Environment details (OS, Python version)
- Steps to reproduce
- Expected vs actual behavior
- Relevant error messages
- Debug mode output if applicable

---

## Support

### Getting Help

- **Documentation**: Review this README and inline code comments
- **Issues**: File issues on GitHub for bugs and feature requests
- **Discussion**: Use GitHub Discussions for questions

### Troubleshooting

**Authentication Failures**

```bash
# Remove stale auth and re-auth
rm ~/.config/chan-hopper.json
python main.py auth --unifi-host <host> --user <user>
```

**Channel Switch Failures**

- Verify AP is reachable from controller
- Check NetworkManager connection is active
- Ensure proper permissions for `nmcli` and `iw`

**iperf3 Connection Issues**

- Verify iperf3 server is running: `iperf3 -s`
- Check firewall allows port 5201
- Test connectivity manually: `ping <iperf-host>`

### Common Errors

| Error | Cause | Solution |
|-------|-------|----------|
| "Unable to auth to controller" | Stale session | Re-run `auth` command |
| "Could not get current channels" | Invalid AP ID | Verify AP ID in controller |
| "Channel switch failed" | AP not responding | Check AP connectivity |
| "iperf3 connection refused" | Server not running | Start iperf3 server |

---

## License

MIT License - see [LICENSE](LICENSE) file for details.

---

*Built with ❤️ for WiFi performance optimization*
