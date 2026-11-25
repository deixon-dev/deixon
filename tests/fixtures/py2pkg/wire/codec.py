def read(sock):
    data = sock.recv(4)
    return ord(data[0]), data[1:]
