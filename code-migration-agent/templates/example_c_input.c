/**
 * Example C source file demonstrating patterns this pipeline handles.
 * This represents a typical Microsoft-style C networking utility module.
 * 
 * Patterns present:
 * - Manual memory management (malloc/free)
 * - Error codes (HRESULT-style)
 * - Platform-specific code (#ifdef _WIN32)
 * - Global state
 * - Pointer arithmetic
 * - Goto-based cleanup
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#include <windows.h>
#include <winsock2.h>
#else
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#endif

// Error codes (Microsoft HRESULT style)
#define S_OK                    0
#define E_OUTOFMEMORY          -1
#define E_INVALIDARG           -2
#define E_FAIL                 -3
#define E_BUFFER_TOO_SMALL     -4

// Global connection pool (thread-unsafe!)
static struct ConnectionPool* g_pool = NULL;
static int g_pool_initialized = 0;

typedef struct {
    char* host;
    int port;
    int timeout_ms;
    int max_retries;
} ConnectionConfig;

typedef struct Connection {
    int socket_fd;
    char* remote_host;
    int remote_port;
    int is_connected;
    unsigned char* recv_buffer;
    size_t recv_buffer_size;
    struct Connection* next;  // Linked list
} Connection;

typedef struct ConnectionPool {
    Connection** connections;
    size_t capacity;
    size_t count;
    int is_initialized;
#ifdef _WIN32
    CRITICAL_SECTION lock;
#else
    pthread_mutex_t lock;
#endif
} ConnectionPool;

/**
 * Initialize a connection with the given configuration.
 * Caller must call connection_destroy() when done.
 * 
 * @param config    Connection parameters
 * @param out_conn  Output: created connection (caller owns)
 * @return S_OK on success, error code on failure
 */
int connection_create(const ConnectionConfig* config, Connection** out_conn) {
    Connection* conn = NULL;
    int result = S_OK;

    // Validate args
    if (!config || !out_conn) {
        return E_INVALIDARG;
    }
    if (!config->host || config->port <= 0 || config->port > 65535) {
        return E_INVALIDARG;
    }

    // Allocate connection
    conn = (Connection*)malloc(sizeof(Connection));
    if (!conn) {
        result = E_OUTOFMEMORY;
        goto cleanup;
    }
    memset(conn, 0, sizeof(Connection));

    // Copy host string
    conn->remote_host = (char*)malloc(strlen(config->host) + 1);
    if (!conn->remote_host) {
        result = E_OUTOFMEMORY;
        goto cleanup;
    }
    strcpy(conn->remote_host, config->host);
    conn->remote_port = config->port;

    // Allocate receive buffer
    conn->recv_buffer_size = 4096;
    conn->recv_buffer = (unsigned char*)malloc(conn->recv_buffer_size);
    if (!conn->recv_buffer) {
        result = E_OUTOFMEMORY;
        goto cleanup;
    }

    // Create socket
#ifdef _WIN32
    conn->socket_fd = (int)socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
#else
    conn->socket_fd = socket(AF_INET, SOCK_STREAM, 0);
#endif
    if (conn->socket_fd < 0) {
        result = E_FAIL;
        goto cleanup;
    }

    *out_conn = conn;
    return S_OK;

cleanup:
    if (conn) {
        free(conn->remote_host);
        free(conn->recv_buffer);
        if (conn->socket_fd >= 0) {
#ifdef _WIN32
            closesocket(conn->socket_fd);
#else
            close(conn->socket_fd);
#endif
        }
        free(conn);
    }
    *out_conn = NULL;
    return result;
}

/**
 * Send data over the connection.
 */
int connection_send(Connection* conn, const void* data, size_t len, size_t* bytes_sent) {
    int sent;
    
    if (!conn || !data || len == 0) {
        return E_INVALIDARG;
    }
    if (!conn->is_connected) {
        return E_FAIL;
    }

    sent = send(conn->socket_fd, (const char*)data, (int)len, 0);
    if (sent < 0) {
        return E_FAIL;
    }

    if (bytes_sent) {
        *bytes_sent = (size_t)sent;
    }
    return S_OK;
}

/**
 * Receive data from the connection.
 * Uses the internal buffer, grows if needed.
 */
int connection_recv(Connection* conn, void* buffer, size_t buffer_size, size_t* bytes_received) {
    int received;
    
    if (!conn || !buffer || buffer_size == 0) {
        return E_INVALIDARG;
    }

    received = recv(conn->socket_fd, (char*)buffer, (int)buffer_size, 0);
    if (received < 0) {
        return E_FAIL;
    }

    if (bytes_received) {
        *bytes_received = (size_t)received;
    }
    return S_OK;
}

/**
 * Destroy a connection and free all resources.
 */
void connection_destroy(Connection* conn) {
    if (!conn) return;

    if (conn->socket_fd >= 0) {
#ifdef _WIN32
        closesocket(conn->socket_fd);
#else
        close(conn->socket_fd);
#endif
    }
    free(conn->remote_host);
    free(conn->recv_buffer);
    free(conn);
}

/**
 * Initialize the global connection pool.
 */
int pool_initialize(size_t capacity) {
    if (g_pool_initialized) {
        return S_OK;  // Already initialized
    }

    g_pool = (ConnectionPool*)malloc(sizeof(ConnectionPool));
    if (!g_pool) {
        return E_OUTOFMEMORY;
    }

    g_pool->connections = (Connection**)calloc(capacity, sizeof(Connection*));
    if (!g_pool->connections) {
        free(g_pool);
        g_pool = NULL;
        return E_OUTOFMEMORY;
    }

    g_pool->capacity = capacity;
    g_pool->count = 0;
    g_pool->is_initialized = 1;

#ifdef _WIN32
    InitializeCriticalSection(&g_pool->lock);
#else
    pthread_mutex_init(&g_pool->lock, NULL);
#endif

    g_pool_initialized = 1;
    return S_OK;
}
