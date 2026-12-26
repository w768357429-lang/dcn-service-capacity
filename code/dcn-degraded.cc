// dcn-degraded.cc —— 阶段一：多平面 AI-DC 降级拓扑下的服务水平容量（ns-3.37 包级）
//
// 拓扑（多轨/多平面 AI 集群的最小可复现模型）
//   - nPod 个 pod，每 pod 有 srvPerPod 台服务器、1 台 ToR、1 台 pod 内交换机(PSW)
//   - P 个平面(spine)。服务器在每个平面上各有一个端口(rail)，经 ToR 上联到该平面
//   - 跨 pod 流量只能走某个平面：srv_i -ToR_a- spine_p -ToR_b- srv_j
//   - pod 内流量走 PSW：srv_i -PSW_a- srv_j
//   因此存在两个共享资源：ToR 上联(=跨 pod 容量 B) 与 pod 内链路(=本地容量 L)，
//   与解析模型 M(beta)=min(B/beta, L/(1-beta)) 一一对应。
//
// 故障：failedPlanes 个平面的 ToR<->spine 链路速率降为 degrade 倍（静态注入，测稳态）
//
// 策略（体现在“一个大请求如何切分到各平面”）：
//   oblivious : 等分到 P 个平面；请求完成时间 = 最慢平面决定  -> 聚合容量 = P*min
//   adaptive  : 按各平面当前容量加权切分                      -> 聚合容量 = sum
//
// 指标：请求完成时间 RCT；服务水平容量 = 满足 RCT<=deadline 的请求字节速率
//
// 用法：
//   ./ns3 run "scratch/dcn-degraded --policy=oblivious --beta=0.5 --lam=150 --failed=1"

#include "ns3/core-module.h"
#include "ns3/internet-module.h"
#include "ns3/network-module.h"
#include "ns3/point-to-point-module.h"
#include "ns3/traffic-control-module.h"

#include <algorithm>
#include <cstring>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <map>
#include <sstream>
#include <string>
#include <vector>

using namespace ns3;

using u32 = uint32_t;
using u64 = uint64_t;

// ------------------------------------------------------------------ 参数
struct Params
{
    u32 nPod = 2;
    u32 srvPerPod = 4;
    u32 planes = 8;
    std::string accessRate = "100Mbps"; // 服务器每平面端口
    std::string uplinkRate = "300Mbps"; // ToR 每平面上联（共享 -> B）
    std::string localRate = "600Mbps";  // pod 内链路（-> L）
    std::string delay = "5us";
    u32 chunks = 256;     // 条带单元数（stripe unit = chunkBytes）
    u32 chunkBytes = 8192; // 8 KB 条带粒度 -> 请求 2 MB
    double beta = 0.5;       // 跨 pod 比例
    double lam = 150.0;      // 全局请求到达率 (req/s)
    u32 failedPlanes = 1;
    double degrade = 0.8;
    // 仅用于容量估计误差敏感性：adaptive 权重使用 estimated d = degrade + estDelta，
    // 实际链路容量仍按 degrade 设置。默认 0 表示精确已知残量比。
    double estDelta = 0.0;
    std::string policy = "oblivious";
    double tEnd = 4.0;
    double tMeasure = 2.0;
    double deadline = 0.25;
    u32 seed = 1;
    u32 mtu = 9000;
    u32 port = 5000;
    u32 sndBufKB = 512; // TCP 发送缓冲（KB），规模扩展时下调以控制内存
    u32 rcvBufKB = 512; // TCP 接收缓冲（KB）
    bool debug = false;
    std::string printNode;
    // 2026-12-13：逐平面 part 完成时间日志；为空则完全不启用（不影响任何既有口径）
    std::string partLog;
};

static Params g;

// ------------------------------------------------------------------ 请求登记
struct Req
{
    u32 nParts = 0;
    u32 done = 0;
    double t0 = 0.0;
    double tDone = 0.0;
    u64 bytes = 0;
    bool local = false;
    // 2026-12-13：仅在 partLog 非空时分配，用于逐平面 part 完成时间日志。
    // 不参与任何统计口径，也不触碰 RNG，故开关日志不改变仿真行为。
    std::vector<double> tPart;      // 每个 part 的完成时刻（绝对时间）
    std::vector<u32> planeOfPart;   // 每个 part 对应的平面号
    std::vector<u64> partBytes;     // 每个 part 的字节数
};

static const u32 kLocalPlane = 0xFFFFFFFFu; // 本地（pod 内）请求的平面哨兵值

static std::map<u64, Req> g_req;
static u64 g_nextId = 1;
static std::vector<double> g_rct;
static std::ofstream g_partLog;
static u64 g_ontimeBytes = 0;
static u64 g_ontimeReq = 0;
static u64 g_totalReq = 0;
static u64 g_recvBytes = 0;

struct Hdr
{
    u64 reqId;
    u32 part;
    u32 nParts;
    u64 bytes;
};

// ------------------------------------------------------------------ 发送端
class Part
{
  public:
    Part(Ptr<Socket> s, u64 reqId, u32 part, u32 nParts, u64 bytes, std::string src,
         std::string dst)
        : m_s(s),
          m_req(reqId),
          m_part(part),
          m_n(nParts),
          m_bytes(bytes),
          m_src(src),
          m_dst(dst)
    {
        m_hdr.reqId = reqId;
        m_hdr.part = part;
        m_hdr.nParts = nParts;
        m_hdr.bytes = bytes;
        m_buf.resize(65536, 0);
    }

    void Start()
    {
        m_t0 = Simulator::Now().GetSeconds();
        m_s->SetSendCallback(MakeCallback(&Part::OnSend, this));
        Pump();
    }

  private:
    void OnSend(Ptr<Socket>, u32)
    {
        Pump();
    }

    void Pump()
    {
        if (m_done)
        {
            return;
        }
        if (!m_hdrSent)
        {
            if (m_s->GetTxAvailable() < sizeof(Hdr))
            {
                Retry();
                return;
            }
            m_s->Send(reinterpret_cast<uint8_t*>(&m_hdr), sizeof(Hdr), 0);
            m_hdrSent = true;
        }
        while (m_sent < m_bytes && m_s->GetTxAvailable() > 0)
        {
            u32 avail = m_s->GetTxAvailable();
            u32 want = static_cast<u32>(std::min<u64>(m_buf.size(), m_bytes - m_sent));
            u32 n = std::min(avail, want);
            int r = m_s->Send(m_buf.data(), n, 0);
            if (r <= 0)
            {
                break;
            }
            m_sent += static_cast<u64>(r);
        }
        if (m_sent >= m_bytes)
        {
            m_done = true;
            m_s->Close();
            if (g.debug && m_req <= 3)
            {
                std::cout << "DBG part req=" << m_req << " part=" << m_part << " src="
                          << m_src << " dst=" << m_dst << " bytes=" << m_bytes
                          << " t0=" << m_t0 << " tSendDone=" << Simulator::Now().GetSeconds()
                          << std::endl;
            }
            return;
        }
        Retry();
    }

    // 兜底：连接未建立或发送缓冲暂满时，1 ms 后重试（OnSend 为主，此为保险）
    void Retry()
    {
        Simulator::Schedule(MilliSeconds(1), &Part::Pump, this);
    }

    Ptr<Socket> m_s;
    u64 m_req;
    u32 m_part;
    u32 m_n;
    u64 m_bytes;
    u64 m_sent = 0;
    bool m_hdrSent = false;
    bool m_done = false;
    double m_t0 = 0.0;
    std::string m_src;
    std::string m_dst;
    Hdr m_hdr{};
    std::vector<uint8_t> m_buf;
};

// ------------------------------------------------------------------ 接收端
class Sink
{
  public:
    explicit Sink(Ptr<Socket> s)
        : m_s(s)
    {
        m_s->SetRecvCallback(MakeCallback(&Sink::OnRecv, this));
    }

  private:
    void OnRecv(Ptr<Socket> s)
    {
        if (m_finished)
        {
            return;
        }
        uint8_t buf[65536];
        while (true)
        {
            // 注意：ns-3 中 Recv 返回 0 既可能是 EOF，也可能是接收缓冲暂时为空，
            // 因此不能用返回值判定完成，改为按 header 声明的字节数判定。
            int n = s->Recv(buf, sizeof(buf), 0);
            if (n <= 0)
            {
                return;
            }
            u32 off = 0;
            if (!m_hdrDone)
            {
                u32 need = sizeof(Hdr) - m_hdrGot;
                u32 take = std::min<u32>(need, static_cast<u32>(n));
                std::memcpy(m_hdrBuf + m_hdrGot, buf, take);
                m_hdrGot += take;
                off = take;
                if (m_hdrGot == sizeof(Hdr))
                {
                    std::memcpy(&m_hdr, m_hdrBuf, sizeof(Hdr));
                    m_hdrDone = true;
                }
            }
            if (m_hdrDone)
            {
                m_got += static_cast<u64>(n - off);
                if (m_got >= m_hdr.bytes)
                {
                    Finish();
                    return;
                }
            }
        }
    }

    void Finish()
    {
        if (m_finished || !m_hdrDone)
        {
            return;
        }
        m_finished = true;
        g_recvBytes += m_got;
        if (g.debug && m_hdr.reqId <= 3)
        {
            std::cout << "DBG recv req=" << m_hdr.reqId << " part=" << m_hdr.part
                      << " bytes=" << m_got << " tRecvDone=" << Simulator::Now().GetSeconds()
                      << std::endl;
        }
        auto it = g_req.find(m_hdr.reqId);
        if (it == g_req.end())
        {
            return;
        }
        Req& r = it->second;
        double now = Simulator::Now().GetSeconds();
        if (!r.tPart.empty() && m_hdr.part < r.tPart.size())
        {
            r.tPart[m_hdr.part] = now;
        }
        r.done++;
        r.tDone = std::max(r.tDone, now);
        if (r.done == r.nParts)
        {
            double rct = r.tDone - r.t0;
            if (r.tDone >= g.tMeasure)
            {
                g_totalReq++;
                g_rct.push_back(rct);
                if (rct <= g.deadline)
                {
                    g_ontimeReq++;
                    g_ontimeBytes += r.bytes;
                }
                if (g_partLog.is_open())
                {
                    // 一行一个请求：reqId t0 local nParts rct [plane tFinish bytes]*
                    g_partLog << m_hdr.reqId << ' ' << std::fixed << std::setprecision(6)
                              << r.t0 << ' ' << (r.local ? 1 : 0) << ' ' << r.nParts << ' '
                              << rct;
                    for (u32 i = 0; i < r.nParts; ++i)
                    {
                        g_partLog << ' ' << r.planeOfPart[i] << ' ' << r.tPart[i] << ' '
                                  << r.partBytes[i];
                    }
                    g_partLog << '\n';
                }
            }
            g_req.erase(it);
        }
    }

    Ptr<Socket> m_s;
    uint8_t m_hdrBuf[sizeof(Hdr)]{};
    u32 m_hdrGot = 0;
    bool m_hdrDone = false;
    bool m_finished = false;
    Hdr m_hdr{};
    u64 m_got = 0;
};

class Listener
{
  public:
    explicit Listener(Ptr<Socket> s)
        : m_s(s)
    {
        m_s->SetAcceptCallback(MakeNullCallback<bool, Ptr<Socket>, const Address&>(),
                               MakeCallback(&Listener::OnAccept, this));
    }

  private:
    void OnAccept(Ptr<Socket> s, const Address&)
    {
        new Sink(s);
    }

    Ptr<Socket> m_s;
};

// ------------------------------------------------------------------ 拓扑
struct Fabric
{
    std::vector<Ptr<Node>> srv;
    std::vector<Ptr<Node>> leaf; // leaf[p * nPod + a]：每平面每 pod 一台（rail switch）
    std::vector<Ptr<Node>> spine;
    std::vector<Ptr<Node>> psw;
    std::vector<std::vector<Ipv4Address>> srvPlane; // [srv][p]
    std::vector<Ipv4Address> srvLocal;
    std::vector<std::vector<Ptr<NetDevice>>> srvPlaneDev;
    std::vector<std::vector<Ipv4Address>> srvPlaneGw;
    std::vector<Ptr<NetDevice>> srvLocalDev;
    std::vector<Ipv4Address> srvLocalGw;
    std::vector<std::vector<Ptr<NetDevice>>> leafUpDev;  // [p][a]
    std::vector<std::vector<Ipv4Address>> leafUpGw;      // [p][a] = spine 侧地址
    std::vector<std::vector<Ptr<NetDevice>>> spineDownDev; // [p][a]
    std::vector<std::vector<Ipv4Address>> spineDownGw;     // [p][a] = leaf 侧地址
    u32 nSrv = 0;
};

static Fabric F;

static void InstallRoutes();

static void
BuildFabric()
{
    const u32 nSrv = g.nPod * g.srvPerPod;
    F.nSrv = nSrv;

    NodeContainer srvC, leafC, spineC, pswC;
    srvC.Create(nSrv);
    leafC.Create(g.planes * g.nPod);
    spineC.Create(g.planes);
    pswC.Create(g.nPod);
    for (u32 i = 0; i < nSrv; ++i)
    {
        F.srv.push_back(srvC.Get(i));
    }
    for (u32 k = 0; k < g.planes * g.nPod; ++k)
    {
        F.leaf.push_back(leafC.Get(k));
    }
    for (u32 p = 0; p < g.planes; ++p)
    {
        F.spine.push_back(spineC.Get(p));
    }
    for (u32 a = 0; a < g.nPod; ++a)
    {
        F.psw.push_back(pswC.Get(a));
    }

    InternetStackHelper stack;
    stack.Install(srvC);
    stack.Install(leafC);
    stack.Install(spineC);
    stack.Install(pswC);

    F.srvPlane.assign(nSrv, std::vector<Ipv4Address>(g.planes));
    F.srvLocal.assign(nSrv, Ipv4Address());
    F.srvPlaneDev.assign(nSrv, std::vector<Ptr<NetDevice>>(g.planes));
    F.srvPlaneGw.assign(nSrv, std::vector<Ipv4Address>(g.planes));
    F.srvLocalDev.assign(nSrv, Ptr<NetDevice>());
    F.srvLocalGw.assign(nSrv, Ipv4Address());
    F.leafUpDev.assign(g.planes, std::vector<Ptr<NetDevice>>(g.nPod));
    F.leafUpGw.assign(g.planes, std::vector<Ipv4Address>(g.nPod));
    F.spineDownDev.assign(g.planes, std::vector<Ptr<NetDevice>>(g.nPod));
    F.spineDownGw.assign(g.planes, std::vector<Ipv4Address>(g.nPod));

    PointToPointHelper access;
    access.SetDeviceAttribute("DataRate", StringValue(g.accessRate));
    access.SetChannelAttribute("Delay", StringValue(g.delay));
    access.SetDeviceAttribute("Mtu", UintegerValue(g.mtu));

    PointToPointHelper local;
    local.SetDeviceAttribute("DataRate", StringValue(g.localRate));
    local.SetChannelAttribute("Delay", StringValue(g.delay));
    local.SetDeviceAttribute("Mtu", UintegerValue(g.mtu));

    Ipv4AddressHelper ip;

    // 服务器 <-> 本平面的 leaf：每平面一个口（rail）
    for (u32 a = 0; a < g.nPod; ++a)
    {
        for (u32 i = 0; i < g.srvPerPod; ++i)
        {
            u32 s = a * g.srvPerPod + i;
            for (u32 p = 0; p < g.planes; ++p)
            {
                NetDeviceContainer d = access.Install(F.srv[s], F.leaf[p * g.nPod + a]);
                std::ostringstream base;
                base << "10." << p << "." << a << "." << (4 * i);
                ip.SetBase(Ipv4Address(base.str().c_str()), Ipv4Mask("255.255.255.252"));
                Ipv4InterfaceContainer ifs = ip.Assign(d);
                F.srvPlane[s][p] = ifs.GetAddress(0);
                F.srvPlaneDev[s][p] = d.Get(0);
                F.srvPlaneGw[s][p] = ifs.GetAddress(1); // 本平面 leaf 的口
            }
        }
    }

    // leaf <-> spine：每平面每 pod 一条上联（pod 内服务器共享 = 跨 pod 容量 B），
    // 故障平面降速。
    for (u32 a = 0; a < g.nPod; ++a)
    {
        for (u32 p = 0; p < g.planes; ++p)
        {
            PointToPointHelper up;
            std::string rate = g.uplinkRate;
            if (p < g.failedPlanes)
            {
                DataRate dr(g.uplinkRate);
                double bps = dr.GetBitRate() * g.degrade;
                std::ostringstream r;
                r << static_cast<u64>(bps) << "bps";
                rate = r.str();
            }
            up.SetDeviceAttribute("DataRate", StringValue(rate));
            up.SetChannelAttribute("Delay", StringValue(g.delay));
            up.SetDeviceAttribute("Mtu", UintegerValue(g.mtu));
            NetDeviceContainer d = up.Install(F.leaf[p * g.nPod + a], F.spine[p]);
            std::ostringstream base;
            base << "10." << p << "." << (a + 16) << ".0";
            ip.SetBase(Ipv4Address(base.str().c_str()), Ipv4Mask("255.255.255.252"));
            Ipv4InterfaceContainer ifs = ip.Assign(d);
            F.leafUpDev[p][a] = d.Get(0);
            F.leafUpGw[p][a] = ifs.GetAddress(1);   // spine 侧
            F.spineDownDev[p][a] = d.Get(1);
            F.spineDownGw[p][a] = ifs.GetAddress(0); // leaf 侧
        }
    }

    // 服务器 <-> PSW：pod 内（= L）
    for (u32 a = 0; a < g.nPod; ++a)
    {
        for (u32 i = 0; i < g.srvPerPod; ++i)
        {
            u32 s = a * g.srvPerPod + i;
            NetDeviceContainer d = local.Install(F.srv[s], F.psw[a]);
            std::ostringstream base;
            base << "192.168." << a << "." << (4 * i);
            ip.SetBase(Ipv4Address(base.str().c_str()), Ipv4Mask("255.255.255.252"));
            Ipv4InterfaceContainer ifs = ip.Assign(d);
            F.srvLocal[s] = ifs.GetAddress(0);
            F.srvLocalDev[s] = d.Get(0);
            F.srvLocalGw[s] = ifs.GetAddress(1); // psw 侧
        }
    }

    InstallRoutes();
}

// 显式静态路由：全局路由会把多宿主服务器当路由器用（同机 8 个平面地址 -> 任意口进），
// 从而绕开平面选择。这里逐跳钉死：
//   服务器 -平面p-> leaf[p][a] -上联-> spine[p] -下联-> leaf[p][b] -> 目的服务器
//   服务器 -本地口-> psw[a] -> 同 pod 目的服务器
static void
InstallRoutes()
{
    Ipv4StaticRoutingHelper srh;

    auto ifIdx = [](Ptr<Node> n, Ptr<NetDevice> dev) -> u32 {
        return n->GetObject<Ipv4>()->GetInterfaceForDevice(dev);
    };

    // 服务器：平面 p 的全部地址 -> 本平面 leaf（经本平面口）
    for (u32 a = 0; a < g.nPod; ++a)
    {
        for (u32 i = 0; i < g.srvPerPod; ++i)
        {
            u32 s = a * g.srvPerPod + i;
            Ptr<Ipv4StaticRouting> sr = srh.GetStaticRouting(F.srv[s]->GetObject<Ipv4>());
            for (u32 p = 0; p < g.planes; ++p)
            {
                std::ostringstream net;
                net << "10." << p << ".0.0";
                sr->AddNetworkRouteTo(Ipv4Address(net.str().c_str()),
                                      Ipv4Mask("255.255.0.0"),
                                      F.srvPlaneGw[s][p],
                                      ifIdx(F.srv[s], F.srvPlaneDev[s][p]));
            }
            // pod 内地址 -> psw（经本地口）
            sr->AddNetworkRouteTo(Ipv4Address("192.168.0.0"),
                                  Ipv4Mask("255.255.0.0"),
                                  F.srvLocalGw[s],
                                  ifIdx(F.srv[s], F.srvLocalDev[s]));
        }
    }

    // leaf[p][a]：其他 pod 的平面 p 地址 -> spine[p]
    for (u32 p = 0; p < g.planes; ++p)
    {
        for (u32 a = 0; a < g.nPod; ++a)
        {
            Ptr<Ipv4StaticRouting> sr =
                srh.GetStaticRouting(F.leaf[p * g.nPod + a]->GetObject<Ipv4>());
            for (u32 b = 0; b < g.nPod; ++b)
            {
                if (b == a)
                {
                    continue; // 本 pod 服务器直连
                }
                std::ostringstream net;
                net << "10." << p << "." << b << ".0";
                sr->AddNetworkRouteTo(Ipv4Address(net.str().c_str()),
                                      Ipv4Mask("255.255.255.0"),
                                      F.leafUpGw[p][a],
                                      ifIdx(F.leaf[p * g.nPod + a], F.leafUpDev[p][a]));
            }
        }
    }

    // spine[p]：pod b 的平面 p 地址 -> leaf[p][b]
    for (u32 p = 0; p < g.planes; ++p)
    {
        Ptr<Ipv4StaticRouting> sr = srh.GetStaticRouting(F.spine[p]->GetObject<Ipv4>());
        for (u32 b = 0; b < g.nPod; ++b)
        {
            std::ostringstream net;
            net << "10." << p << "." << b << ".0";
            sr->AddNetworkRouteTo(Ipv4Address(net.str().c_str()),
                                  Ipv4Mask("255.255.255.0"),
                                  F.spineDownGw[p][b],
                                  ifIdx(F.spine[p], F.spineDownDev[p][b]));
        }
    }
}

static void
PrintRoutes(const std::string& who)
{
    if (who.empty())
    {
        return;
    }
    Ptr<OutputStreamWrapper> osw = Create<OutputStreamWrapper>(&std::cout);
    Ptr<Node> n;
    if (who.rfind("srv", 0) == 0)
    {
        n = F.srv[static_cast<u32>(std::stoul(who.substr(3)))];
    }
    else if (who.rfind("leaf", 0) == 0)
    {
        n = F.leaf[static_cast<u32>(std::stoul(who.substr(4)))];
    }
    else if (who.rfind("spine", 0) == 0)
    {
        n = F.spine[static_cast<u32>(std::stoul(who.substr(5)))];
    }
    else if (who.rfind("psw", 0) == 0)
    {
        n = F.psw[static_cast<u32>(std::stoul(who.substr(3)))];
    }
    else
    {
        return;
    }
    n->GetObject<Ipv4>()->GetRoutingProtocol()->PrintRoutingTable(osw, Time::S);
}

// ------------------------------------------------------------------ 监听
static void
StartListeners()
{
    for (u32 s = 0; s < F.nSrv; ++s)
    {
        for (u32 p = 0; p < g.planes; ++p)
        {
            Ptr<Socket> l = Socket::CreateSocket(F.srv[s], TcpSocketFactory::GetTypeId());
            l->Bind(InetSocketAddress(F.srvPlane[s][p], g.port));
            l->Listen();
            new Listener(l);
        }
        Ptr<Socket> l = Socket::CreateSocket(F.srv[s], TcpSocketFactory::GetTypeId());
        l->Bind(InetSocketAddress(F.srvLocal[s], g.port));
        l->Listen();
        new Listener(l);
    }
}

// ------------------------------------------------------------------ 切分策略
static std::vector<u32>
AllocateChunks()
{
    std::vector<u32> n(g.planes, 0);
    if (g.policy == "adaptive")
    {
        // 权重按（可能带估计偏差的）残量比分配；采用最大余数法补齐整数 chunk，
        // 避免把余数固定补给 plane 0 而对故障平面造成系统性超载。
        double estDegrade = g.degrade + g.estDelta;
        if (estDegrade < 0.05)
        {
            estDegrade = 0.05;
        }
        if (estDegrade > 1.0)
        {
            estDegrade = 1.0;
        }
        double wsum = 0.0;
        std::vector<double> w(g.planes, 1.0);
        for (u32 p = 0; p < g.planes; ++p)
        {
            if (p < g.failedPlanes)
            {
                w[p] = estDegrade;
            }
            wsum += w[p];
        }
        std::vector<double> frac(g.planes, 0.0);
        u32 used = 0;
        for (u32 p = 0; p < g.planes; ++p)
        {
            double exact = g.chunks * w[p] / wsum;
            n[p] = static_cast<u32>(exact);
            frac[p] = exact - n[p];
            used += n[p];
        }
        std::vector<u32> order(g.planes);
        for (u32 p = 0; p < g.planes; ++p)
        {
            order[p] = p;
        }
        std::stable_sort(order.begin(), order.end(),
                         [&frac](u32 a, u32 b) { return frac[a] > frac[b]; });
        u32 rem = g.chunks - used;
        for (u32 j = 0; j < rem; ++j)
        {
            n[order[j % g.planes]]++;
        }
    }
    else // oblivious：等分
    {
        u32 base = g.chunks / g.planes;
        u32 rem = g.chunks % g.planes;
        for (u32 p = 0; p < g.planes; ++p)
        {
            n[p] = base + (p < rem ? 1 : 0);
        }
    }
    return n;
}

// ------------------------------------------------------------------ 请求生成
static Ptr<UniformRandomVariable> g_u;
static Ptr<ExponentialRandomVariable> g_exp;

static void
LaunchRequest()
{
    u32 src = g_u->GetInteger(0, F.nSrv - 1);
    u32 pod = src / g.srvPerPod;
    bool cross = (g_u->GetValue() < g.beta);
    u32 dst;
    if (cross)
    {
        u32 other = (pod + 1 + g_u->GetInteger(0, g.nPod - 2)) % g.nPod;
        dst = other * g.srvPerPod + g_u->GetInteger(0, g.srvPerPod - 1);
    }
    else
    {
        dst = pod * g.srvPerPod + g_u->GetInteger(0, g.srvPerPod - 1);
        if (dst == src)
        {
            dst = pod * g.srvPerPod + ((src % g.srvPerPod) + 1) % g.srvPerPod;
        }
    }

    u64 id = g_nextId++;
    Req r;
    r.t0 = Simulator::Now().GetSeconds();
    r.local = !cross;
    r.bytes = static_cast<u64>(g.chunks) * g.chunkBytes;
    g_req[id] = r;

    if (!cross)
    {
        Ptr<Socket> s = Socket::CreateSocket(F.srv[src], TcpSocketFactory::GetTypeId());
        s->Bind(InetSocketAddress(F.srvLocal[src], 0));
        s->Connect(InetSocketAddress(F.srvLocal[dst], g.port));
        g_req[id].nParts = 1;
        if (!g.partLog.empty())
        {
            g_req[id].tPart.assign(1, 0.0);
            g_req[id].planeOfPart.assign(1, kLocalPlane);
            g_req[id].partBytes.assign(1, r.bytes);
        }
        std::ostringstream a, b;
        a << F.srvLocal[src] << "->" << F.srvLocal[dst] << "(local)";
        (new Part(s, id, 0, 1, r.bytes, a.str(), b.str()))->Start();
    }
    else
    {
        std::vector<u32> alloc = AllocateChunks();
        u32 nParts = 0;
        for (u32 p = 0; p < g.planes; ++p)
        {
            if (alloc[p] == 0)
            {
                continue;
            }
            Ptr<Socket> s = Socket::CreateSocket(F.srv[src], TcpSocketFactory::GetTypeId());
            s->Bind(InetSocketAddress(F.srvPlane[src][p], 0));
            s->Connect(InetSocketAddress(F.srvPlane[dst][p], g.port));
            std::ostringstream a;
            a << F.srvPlane[src][p] << "->" << F.srvPlane[dst][p] << "(plane" << p << ")";
            (new Part(s, id, nParts, 0, static_cast<u64>(alloc[p]) * g.chunkBytes, a.str(),
                      a.str()))
                ->Start();
            if (!g.partLog.empty())
            {
                g_req[id].planeOfPart.push_back(p);
                g_req[id].partBytes.push_back(static_cast<u64>(alloc[p]) * g.chunkBytes);
            }
            nParts++;
        }
        g_req[id].nParts = nParts;
        if (!g.partLog.empty())
        {
            g_req[id].tPart.assign(nParts, 0.0);
        }
    }

    double dt = g_exp->GetValue();
    Simulator::Schedule(Seconds(dt), &LaunchRequest);
}

// ------------------------------------------------------------------ main
int
main(int argc, char* argv[])
{
    CommandLine cmd(__FILE__);
    cmd.AddValue("nPod", "pods", g.nPod);
    cmd.AddValue("srvPerPod", "servers per pod", g.srvPerPod);
    cmd.AddValue("planes", "planes", g.planes);
    cmd.AddValue("accessRate", "server plane port rate", g.accessRate);
    cmd.AddValue("uplinkRate", "ToR uplink rate per plane", g.uplinkRate);
    cmd.AddValue("localRate", "pod-local link rate", g.localRate);
    cmd.AddValue("chunks", "chunks per request", g.chunks);
    cmd.AddValue("chunkBytes", "bytes per chunk", g.chunkBytes);
    cmd.AddValue("beta", "cross-pod fraction", g.beta);
    cmd.AddValue("lam", "request arrival rate (req/s)", g.lam);
    cmd.AddValue("failed", "failed planes", g.failedPlanes);
    cmd.AddValue("degrade", "residual capacity ratio", g.degrade);
    cmd.AddValue("estDelta", "bias added to residual ratio used by adaptive weights (sensitivity only)",
                 g.estDelta);
    cmd.AddValue("policy", "oblivious|adaptive", g.policy);
    cmd.AddValue("tEnd", "sim end", g.tEnd);
    cmd.AddValue("tMeasure", "measure start", g.tMeasure);
    cmd.AddValue("deadline", "SLO deadline (s)", g.deadline);
    cmd.AddValue("seed", "seed", g.seed);
    cmd.AddValue("mtu", "MTU", g.mtu);
    cmd.AddValue("sndBufKB", "TCP send buffer (KB)", g.sndBufKB);
    cmd.AddValue("rcvBufKB", "TCP recv buffer (KB)", g.rcvBufKB);
    cmd.AddValue("debug", "debug", g.debug);
    cmd.AddValue("printNode", "print routing table of node, e.g. srv6/leaf0/spine0/psw0",
                 g.printNode);
    cmd.AddValue("partLog", "per-plane part completion log file (empty = disabled)",
                 g.partLog);
    cmd.Parse(argc, argv);

    if (!g.partLog.empty())
    {
        g_partLog.open(g.partLog.c_str());
        if (!g_partLog.is_open())
        {
            std::cerr << "cannot open partLog: " << g.partLog << std::endl;
            return 1;
        }
    }

    RngSeedManager::SetSeed(1);
    RngSeedManager::SetRun(g.seed);

    Config::SetDefault("ns3::TcpL4Protocol::SocketType", TypeIdValue(TcpCubic::GetTypeId()));
    Config::SetDefault("ns3::TcpSocket::SegmentSize", UintegerValue(g.mtu - 40));
    // 缓冲按 BDP 量级给足即可：100 Mbps x 10 us RTT 的 BDP 只有百字节量级，
    // 512 KB 远大于需求。给 4 MB 会在高并发（数百并发 socket）下把 5 GB 的虚拟机撑爆。
    // 规模扩展（16/32 台）时并发 socket 数翻倍/四倍，可下调到 256 KB（BDP=62.5 KB，仍是 4 倍）。
    Config::SetDefault("ns3::TcpSocket::SndBufSize", UintegerValue(g.sndBufKB * 1024));
    Config::SetDefault("ns3::TcpSocket::RcvBufSize", UintegerValue(g.rcvBufKB * 1024));

    g_u = CreateObject<UniformRandomVariable>();
    g_exp = CreateObject<ExponentialRandomVariable>();
    g_exp->SetAttribute("Mean", DoubleValue(1.0 / g.lam));

    BuildFabric();
    if (!g.printNode.empty())
    {
        PrintRoutes(g.printNode);
        return 0;
    }
    StartListeners();

    Simulator::Schedule(Seconds(g_exp->GetValue()), &LaunchRequest);
    Simulator::Stop(Seconds(g.tEnd));
    Simulator::Run();

    double win = g.tEnd - g.tMeasure;
    double goodput = static_cast<double>(g_ontimeBytes) * 8.0 / win; // bps
    double ontimeFrac = g_totalReq ? static_cast<double>(g_ontimeReq) / g_totalReq : 0.0;
    double p50 = 0, p90 = 0, p95 = 0, p99 = 0, p999 = 0, mean = 0;
    // 多档 deadline 的准时率：一次运行覆盖全部 SLO 档位，
    // 避免每个 deadline 重跑一遍二分（阶段二 deadline 敏感性扫描用）。
    static const double kDl[] = {0.1, 0.25, 0.5, 1.0, 2.0};
    const int kNDl = 5;
    double ontimeMulti[kNDl];
    for (int i = 0; i < kNDl; ++i)
    {
        ontimeMulti[i] = 0.0;
    }
    if (!g_rct.empty())
    {
        std::sort(g_rct.begin(), g_rct.end());
        mean = 0;
        for (double v : g_rct)
        {
            mean += v;
        }
        mean /= g_rct.size();
        const size_t n = g_rct.size();
        p50 = g_rct[static_cast<size_t>(0.50 * (n - 1))];
        p90 = g_rct[static_cast<size_t>(0.90 * (n - 1))];
        p95 = g_rct[static_cast<size_t>(0.95 * (n - 1))];
        p99 = g_rct[static_cast<size_t>(0.99 * (n - 1))];
        p999 = g_rct[static_cast<size_t>(0.999 * (n - 1))];
        for (int i = 0; i < kNDl; ++i)
        {
            size_t cnt = 0;
            for (double v : g_rct)
            {
                if (v <= kDl[i])
                {
                    ++cnt;
                }
            }
            ontimeMulti[i] = static_cast<double>(cnt) / n;
        }
    }

    std::cout << std::fixed << std::setprecision(4) << "RESULT {"
              << "\"policy\":\"" << g.policy << "\","
              << "\"nPod\":" << g.nPod << ","
              << "\"srvPerPod\":" << g.srvPerPod << ","
              << "\"planes\":" << g.planes << ","
              << "\"sndBufKB\":" << g.sndBufKB << ","
              << "\"rcvBufKB\":" << g.rcvBufKB << ","
              << "\"beta\":" << g.beta << ","
              << "\"lam\":" << g.lam << ","
              << "\"failed\":" << g.failedPlanes << ","
              << "\"estDelta\":" << g.estDelta << ","
              << "\"seed\":" << g.seed << ","
              << "\"access\":\"" << g.accessRate << "\","
              << "\"uplink\":\"" << g.uplinkRate << "\","
              << "\"local\":\"" << g.localRate << "\","
              << "\"reqs\":" << g_totalReq << ","
              << "\"recvMB\":" << g_recvBytes / 1048576.0 << ","
              << "\"ontimeFrac\":" << ontimeFrac << ","
              << "\"deadlines\":[0.1000,0.2500,0.5000,1.0000,2.0000],"
              << "\"ontime\":[";
    for (int i = 0; i < kNDl; ++i)
    {
        std::cout << (i ? "," : "") << ontimeMulti[i];
    }
    std::cout << "],"
              << "\"goodputMbps\":" << goodput / 1e6 << ","
              << "\"rctMean\":" << mean << ","
              << "\"rctP50\":" << p50 << ","
              << "\"rctP90\":" << p90 << ","
              << "\"rctP95\":" << p95 << ","
              << "\"rctP99\":" << p99 << ","
              << "\"rctP999\":" << p999 << "}" << std::endl;

    if (g_partLog.is_open())
    {
        g_partLog.close();
    }

    Simulator::Destroy();
    return 0;
}
