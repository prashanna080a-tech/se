//! Network Connection Module - Translated from C
//!
//! This is an EXAMPLE of what the translation pipeline produces.
//! Original: templates/example_c_input.c
//!
//! Key transformations applied:
//! - malloc/free → owned types (Box, String, Vec)
//! - Error codes → Result<T, ConnectionError>
//! - goto cleanup → Drop trait (RAII)
//! - Global state → Arc<Mutex<Pool>>
//! - #ifdef → cfg attributes
//! - void* → typed parameters
//! - Output parameters → return values

use std::io::{self, Read, Write};
use std::net::{TcpStream, ToSocketAddrs};
use std::sync::{Arc, Mutex, Once};
use std::time::Duration;
use thiserror::Error;

// ─── Error Types ─────────────────────────────────────────────────────────────

/// Errors that can occur during connection operations.
/// Replaces C-style error codes (S_OK, E_OUTOFMEMORY, etc.)
#[derive(Debug, Error)]
pub enum ConnectionError {
    #[error("invalid argument: {0}")]
    InvalidArgument(String),

    #[error("out of memory")]
    OutOfMemory,

    #[error("connection failed: {0}")]
    ConnectionFailed(String),

    #[error("not connected")]
    NotConnected,

    #[error("I/O error: {0}")]
    Io(#[from] io::Error),

    #[error("buffer too small: need {needed}, have {available}")]
    BufferTooSmall { needed: usize, available: usize },

    #[error("pool not initialized")]
    PoolNotInitialized,
}

pub type Result<T> = std::result::Result<T, ConnectionError>;

// ─── Connection Configuration ────────────────────────────────────────────────

/// Connection parameters.
/// Replaces the C `ConnectionConfig` struct.
#[derive(Debug, Clone)]
pub struct ConnectionConfig {
    pub host: String,
    pub port: u16,
    pub timeout: Duration,
    pub max_retries: u32,
}

impl ConnectionConfig {
    /// Create a new configuration with validation.
    pub fn new(host: impl Into<String>, port: u16) -> Result<Self> {
        let host = host.into();
        if host.is_empty() {
            return Err(ConnectionError::InvalidArgument(
                "host cannot be empty".into(),
            ));
        }
        if port == 0 {
            return Err(ConnectionError::InvalidArgument(
                "port must be > 0".into(),
            ));
        }

        Ok(Self {
            host,
            port,
            timeout: Duration::from_secs(30),
            max_retries: 3,
        })
    }

    /// Builder method for timeout.
    pub fn with_timeout(mut self, timeout: Duration) -> Self {
        self.timeout = timeout;
        self
    }

    /// Builder method for max retries.
    pub fn with_max_retries(mut self, max_retries: u32) -> Self {
        self.max_retries = max_retries;
        self
    }
}

// ─── Connection ──────────────────────────────────────────────────────────────

/// A network connection.
///
/// Replaces the C `Connection` struct. Key differences:
/// - No manual memory management (String owns its data)
/// - No null checks needed (Option<TcpStream> for unconnected state)
/// - Drop trait handles cleanup (replaces connection_destroy)
/// - No linked list pointer (pool manages connections separately)
pub struct Connection {
    stream: Option<TcpStream>,
    remote_host: String,
    remote_port: u16,
    recv_buffer: Vec<u8>,
}

impl Connection {
    /// Create a new connection from configuration.
    ///
    /// Replaces `connection_create()`. No output parameter needed —
    /// returns the connection directly as Result<Connection>.
    ///
    /// # Errors
    /// - `InvalidArgument` if config is invalid
    /// - `ConnectionFailed` if socket creation fails
    pub fn new(config: &ConnectionConfig) -> Result<Self> {
        // OWNERSHIP: Connection owns its host string (cloned from config)
        Ok(Self {
            stream: None,
            remote_host: config.host.clone(),
            remote_port: config.port,
            recv_buffer: Vec::with_capacity(4096),
        })
    }

    /// Connect to the remote host.
    pub fn connect(&mut self) -> Result<()> {
        let addr = format!("{}:{}", self.remote_host, self.remote_port);
        let socket_addr = addr
            .to_socket_addrs()
            .map_err(|e| ConnectionError::ConnectionFailed(e.to_string()))?
            .next()
            .ok_or_else(|| {
                ConnectionError::ConnectionFailed("could not resolve address".into())
            })?;

        let stream = TcpStream::connect(socket_addr)?;
        self.stream = Some(stream);
        Ok(())
    }

    /// Send data over the connection.
    ///
    /// Replaces `connection_send()`.
    /// Returns bytes sent instead of using output parameter.
    ///
    /// # Errors
    /// - `NotConnected` if not connected
    /// - `Io` on send failure
    pub fn send(&mut self, data: &[u8]) -> Result<usize> {
        if data.is_empty() {
            return Err(ConnectionError::InvalidArgument(
                "data cannot be empty".into(),
            ));
        }

        let stream = self
            .stream
            .as_mut()
            .ok_or(ConnectionError::NotConnected)?;

        let bytes_sent = stream.write(data)?;
        Ok(bytes_sent)
    }

    /// Receive data from the connection.
    ///
    /// Replaces `connection_recv()`.
    /// Returns a slice of the received data.
    ///
    /// # Errors
    /// - `NotConnected` if not connected
    /// - `Io` on receive failure
    pub fn recv(&mut self, buffer: &mut [u8]) -> Result<usize> {
        if buffer.is_empty() {
            return Err(ConnectionError::InvalidArgument(
                "buffer cannot be empty".into(),
            ));
        }

        let stream = self
            .stream
            .as_mut()
            .ok_or(ConnectionError::NotConnected)?;

        let bytes_read = stream.read(buffer)?;
        Ok(bytes_read)
    }

    /// Check if connection is active.
    pub fn is_connected(&self) -> bool {
        self.stream.is_some()
    }
}

/// Drop implementation replaces `connection_destroy()`.
/// Resources are freed automatically when Connection goes out of scope.
/// No manual free() calls needed — this is the power of RAII in Rust.
impl Drop for Connection {
    fn drop(&mut self) {
        // TcpStream::drop() closes the socket automatically.
        // String::drop() frees the host string.
        // Vec::drop() frees the receive buffer.
        // We don't need to do anything manually!
        if self.stream.is_some() {
            // Log disconnection in production
        }
    }
}

// ─── Connection Pool ─────────────────────────────────────────────────────────

/// Thread-safe connection pool.
///
/// Replaces the C global `g_pool` and `ConnectionPool` struct.
/// Key improvements:
/// - Arc<Mutex<>> instead of global + CRITICAL_SECTION
/// - No manual initialization needed (lazy_static pattern)
/// - Type-safe capacity management
/// - No use-after-free possible
pub struct ConnectionPool {
    connections: Vec<Option<Connection>>,
    capacity: usize,
}

impl ConnectionPool {
    /// Create a new pool with the given capacity.
    fn new(capacity: usize) -> Self {
        Self {
            connections: (0..capacity).map(|_| None).collect(),
            capacity,
        }
    }

    /// Get a connection from the pool.
    pub fn acquire(&mut self, config: &ConnectionConfig) -> Result<&mut Connection> {
        // Find an empty slot
        let slot = self
            .connections
            .iter()
            .position(|c| c.is_none())
            .ok_or(ConnectionError::ConnectionFailed(
                "pool exhausted".into(),
            ))?;

        let conn = Connection::new(config)?;
        self.connections[slot] = Some(conn);
        
        // SAFETY: We just inserted into this slot, so unwrap is safe
        Ok(self.connections[slot].as_mut().unwrap())
    }

    /// Return a connection to the pool (release it).
    pub fn release(&mut self, index: usize) {
        if index < self.connections.len() {
            self.connections[index] = None; // Drop cleans up
        }
    }

    /// Get current pool utilization.
    pub fn active_count(&self) -> usize {
        self.connections.iter().filter(|c| c.is_some()).count()
    }
}

/// Global pool instance — replaces C global variable.
/// Thread-safe via Arc<Mutex<>> instead of CRITICAL_SECTION.
static POOL_INIT: Once = Once::new();
static mut GLOBAL_POOL: Option<Arc<Mutex<ConnectionPool>>> = None;

/// Get or initialize the global connection pool.
///
/// Replaces `pool_initialize()`. Uses `Once` for thread-safe initialization.
///
/// # Safety
/// Uses `unsafe` for global static access — this is the one place
/// where we accept unsafe because it replaces C's global pattern.
pub fn get_global_pool(capacity: usize) -> Arc<Mutex<ConnectionPool>> {
    unsafe {
        POOL_INIT.call_once(|| {
            GLOBAL_POOL = Some(Arc::new(Mutex::new(ConnectionPool::new(capacity))));
        });
        GLOBAL_POOL.clone().expect("pool must be initialized")
    }
}

// ─── Tests ───────────────────────────────────────────────────────────────────

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_config_validation() {
        // Valid config
        let config = ConnectionConfig::new("localhost", 8080);
        assert!(config.is_ok());

        // Invalid: empty host
        let config = ConnectionConfig::new("", 8080);
        assert!(matches!(config, Err(ConnectionError::InvalidArgument(_))));

        // Invalid: port 0
        let config = ConnectionConfig::new("localhost", 0);
        assert!(matches!(config, Err(ConnectionError::InvalidArgument(_))));
    }

    #[test]
    fn test_connection_not_connected() {
        let config = ConnectionConfig::new("localhost", 9999).unwrap();
        let mut conn = Connection::new(&config).unwrap();

        assert!(!conn.is_connected());
        assert!(matches!(
            conn.send(b"hello"),
            Err(ConnectionError::NotConnected)
        ));
    }

    #[test]
    fn test_connection_empty_send() {
        let config = ConnectionConfig::new("localhost", 9999).unwrap();
        let mut conn = Connection::new(&config).unwrap();

        assert!(matches!(
            conn.send(b""),
            Err(ConnectionError::InvalidArgument(_))
        ));
    }

    #[test]
    fn test_pool_capacity() {
        let mut pool = ConnectionPool::new(2);
        assert_eq!(pool.active_count(), 0);

        let config = ConnectionConfig::new("localhost", 8080).unwrap();
        let _ = pool.acquire(&config).unwrap();
        assert_eq!(pool.active_count(), 1);
    }

    #[test]
    fn test_pool_exhaustion() {
        let mut pool = ConnectionPool::new(1);
        let config = ConnectionConfig::new("localhost", 8080).unwrap();

        // Fill the pool
        let _ = pool.acquire(&config).unwrap();

        // Should fail - pool is full
        let result = pool.acquire(&config);
        assert!(matches!(result, Err(ConnectionError::ConnectionFailed(_))));
    }
}
